"""SAM-Audio model adapter."""

import gc
import json
import os
import time
import zipfile
from pathlib import Path

import numpy as np
from runtime.models import get, is_enabled, sam_device
from stages.checkpoints import is_packed
from stages.postprocess.utils import SAMPLE_RATE


def stream_batch_size(device):
    return max(1, min(2, int(os.getenv("LIGHTDUBBER_SAM_BATCH_SIZE", "2")))) if device.startswith("cuda") else 1


def load_sam(model_dir, text_encoder_dir, device):
    model_dir, text_encoder_dir = Path(model_dir).resolve(), Path(text_encoder_dir).resolve()
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", MODELSCOPE_OFFLINE="1")
    import torch
    from stages.fp8 import load_packed_model
    from stages.separation.models.sam_audio import SAMAudio, SAMAudioProcessor
    from stages.separation.models.sam_audio.config import SAMAudioConfig

    def load():
        config = json.loads((model_dir / "config.json").read_text())
        config["text_encoder"] = {**config.get("text_encoder", {}), "name": str(text_encoder_dir)}
        config.update(span_predictor=None, visual_ranker=None, text_ranker=None)
        # Dubbing only supplies text and timing anchors. The vision backbone is
        # never called for these inputs and can occupy several GB on every GPU.
        if is_packed(model_dir):
            from accelerate import init_empty_weights
            with init_empty_weights(include_buffers=False):
                model = SAMAudio(SAMAudioConfig(**config), include_vision=False, load_text_weights=False)
            model = load_packed_model(model, model_dir, device)
            model.text_encoder.enable_fp8_feedforward()
        else:
            model = SAMAudio(SAMAudioConfig(**config), include_vision=False)
            checkpoint = model_dir / "checkpoint.pt"
            state = torch.load(checkpoint, map_location="cpu", weights_only=True, mmap=zipfile.is_zipfile(checkpoint))
            model.load_state_dict({k: v for k, v in state.items() if not k.startswith("vision_encoder.")}, strict=True)
            del state
            model = model.eval().to(device)
        processor = SAMAudioProcessor.from_pretrained(str(model_dir))
        if device.startswith("cuda"):
            if torch.cuda.is_bf16_supported() and os.getenv("LIGHTDUBBER_SAM_BF16_CODEC", "1") == "1":
                model.audio_codec.enable_fast_cuda()
            if os.getenv("LIGHTDUBBER_SAM_PACK_PROJECTIONS", "1") == "1":
                for layer in model.transformer.layers:
                    layer.pack_fp8_projections()
            if os.environ.get("LIGHTDUBBER_SAM_COMPILE") == "1":
                for layer in model.transformer.layers:
                    layer.compile(dynamic=True)
            seconds = float(os.environ.get("LIGHTDUBBER_SAM_WARMUP_SECONDS", "0"))
            if seconds <= 0 and os.getenv("DUB_VRAM_LOCK"):
                model.transformer.cpu()
                torch.cuda.empty_cache()
            if seconds > 0:
                started = time.perf_counter()
                size = stream_batch_size(device)
                batch = processor(audios=[torch.zeros(1, round(seconds * SAMPLE_RATE))] * size,
                                  descriptions=["speech"] * size, anchors=[[("+", 0.0, seconds)]] * size).to(device)
                with sam_device(model, device), torch.random.fork_rng(devices=[torch.device(device)]), torch.inference_mode():
                    model.separate(batch)
                torch.cuda.synchronize(device)
                print(f"SAM {seconds:g}s warmup took {time.perf_counter() - started:.2f}s", flush=True)
        return model, processor

    return get(("sam_audio", str(model_dir), str(text_encoder_dir), device), load)


class SAMSession:
    def __init__(self, model_dir, text_encoder_dir, device):
        import torch

        self.torch, self.device = torch, device
        self.batch_size = stream_batch_size(device)
        self.model, self.processor = load_sam(model_dir, text_encoder_dir, device)
        if self.processor.audio_sampling_rate != SAMPLE_RATE:
            raise ValueError("SAM checkpoint must use the 48 kHz source timeline")

    def separate(self, audio, description, seed, anchors=None):
        with sam_device(self.model, self.device):
            return self.separate_many([(audio, seed, anchors)], description)[0]

    def separate_many(self, requests, description):
        torch = self.torch
        tracks = []
        streams = []
        dual_mono = []
        for index, (audio, seed, anchors) in enumerate(requests):
            if anchors == []:
                tracks.append((np.zeros_like(audio), audio.copy()))
                continue
            tracks.append((np.empty_like(audio), np.empty_like(audio)))
            # SAM averages input channels. Keep stereo independent and reuse exact dual mono.
            channels = 2
            if np.array_equal(audio[:, 0], audio[:, 1]):
                channels = 1
                dual_mono.append(index)
            streams.extend((index, ch, audio[:, ch], seed, anchors) for ch in range(channels))

        def predict(group):
            audios = []
            for _, _, samples, _, _ in group:
                values = torch.from_numpy(np.ascontiguousarray(samples)).unsqueeze(0)
                if values.size(-1) < self.processor.audio_hop_length:
                    values = torch.nn.functional.pad(values, (0, self.processor.audio_hop_length - values.size(-1)))
                audios.append(values)
            batch = self.processor(audios=audios, descriptions=[description] * len(group),
                                   anchors=[s[4] or [] for s in group]).to(self.device)
            with torch.inference_mode():
                separated = self.model.separate(batch, seeds=[s[3] for s in group])
            for i, (index, ch, samples, _, _) in enumerate(group):
                for out, predictions in zip(tracks[index], (separated.target, separated.residual), strict=True):
                    values = predictions[i].float().cpu().numpy().reshape(-1)[:len(samples)]
                    if len(values) != len(samples) or not np.isfinite(values).all():
                        raise ValueError("SAM returned incomplete or nonfinite target/residual")
                    out[:, ch] = values

        i = 0
        while i < len(streams):
            # Match input lengths so codec padding and anchors have the same timeline as serial inference.
            count = 1
            if self.batch_size > 1 and i + 1 < len(streams) and len(streams[i][2]) == len(streams[i + 1][2]):
                count = 2
            group = streams[i:i + count]
            try:
                predict(group)
            except torch.cuda.OutOfMemoryError:
                if count == 1:
                    raise
            else:
                i += count
                continue
            torch.cuda.empty_cache()
            self.batch_size = 1
        for index in dual_mono:
            for out in tracks[index]:
                out[:, 1] = out[:, 0]
        return tracks

    def close(self):
        del self.model, self.processor
        if not is_enabled():
            gc.collect()
        if self.device.startswith("cuda"):
            # Local TTS shares this GPU through a different CUDA allocator.
            with self.torch.cuda.device(self.device):
                self.torch.cuda.empty_cache()
