"""Translation prompts and local/API speech model adapters."""

import hashlib
import io
from importlib import import_module
import json
import math
import os
import random
import time
from collections import defaultdict
from contextlib import contextmanager
from functools import lru_cache, partial
from pathlib import Path

import numpy as np
import soundfile as sf

from runtime.clients import LightX2VSpeechSynthesizer, SpeechSynthesizer
from runtime.config import LIGHTX2V_TTS_MODEL
from runtime.execution import call_function
from runtime.languages import DUBBING_LANGUAGES
from runtime.models import get
from runtime.progress import publish, snapshot
from runtime.utils import file_signature as signature
from runtime.utils import read_json, write_json
from stages.checkpoints import FP8_MANIFEST, is_packed
from stages.speech.utils import audio_signature, record_timing

QWEN_TTS_FILES = ["config.json", "model.safetensors", "speech_tokenizer/config.json",
                  "speech_tokenizer/model.safetensors"]


def dialogue_context(record, conversation):
    position = next((index for index, item in enumerate(conversation)
                     if item["id"] == record["id"]), len(conversation))
    neighbors = conversation[max(0, position - 8):position + 9]
    previous = next((item for item in reversed(conversation[:position])
                     if item["speaker_id"] == record["speaker_id"]), None)
    if previous is not None and previous not in neighbors:
        neighbors = [previous, *neighbors]
    lines = [f"{item['id']} ({item['speaker_id']}): {item['text'][:160]}"
             for item in neighbors if item["id"] != record["id"]]
    original_sentence = record.get("source_asr_text", "")
    if original_sentence and original_sentence != record["text"] and record["text"] in original_sentence:
        lines.insert(0, f"Original ASR sentence (context only): {original_sentence[:320]}")
    return "\n".join(lines)


def validate_qwen_assets(model_dir):
    names = QWEN_TTS_FILES
    if is_packed(model_dir):
        names = [*names[:-1], FP8_MANIFEST, "generation_config.json", "speech_tokenizer/preprocessor_config.json"]
    paths = [Path(model_dir) / name for name in names]
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(path)
    return paths


def load_packed_qwen(directory, device, dtype):
    from accelerate import init_empty_weights
    from qwen_tts import Qwen3TTSModel, Qwen3TTSTokenizer
    from qwen_tts.core import Qwen3TTSTokenizerV2Config, Qwen3TTSTokenizerV2Model
    from qwen_tts.core.models import Qwen3TTSConfig, Qwen3TTSForConditionalGeneration, Qwen3TTSProcessor
    from transformers import AutoFeatureExtractor
    from stages.fp8 import load_packed_model

    tokenizer_dir = directory / "speech_tokenizer"
    with init_empty_weights(include_buffers=False):
        model = Qwen3TTSForConditionalGeneration._from_config(
            Qwen3TTSConfig.from_pretrained(directory), dtype=dtype, attn_implementation="sdpa")
        codec = Qwen3TTSTokenizerV2Model._from_config(
            Qwen3TTSTokenizerV2Config.from_pretrained(tokenizer_dir), dtype=dtype)
    model = load_packed_model(model, directory, device)
    tokenizer = Qwen3TTSTokenizer()
    tokenizer.model = load_packed_model(codec, directory, device, prefix="speech_tokenizer.")
    tokenizer.config, tokenizer.device = tokenizer.model.config, tokenizer.model.device
    tokenizer.feature_extractor = AutoFeatureExtractor.from_pretrained(tokenizer_dir)
    model.load_speech_tokenizer(tokenizer)
    model.load_generate_config(json.loads((directory / "generation_config.json").read_text()))
    processor = Qwen3TTSProcessor.from_pretrained(directory, fix_mistral_regex=True)
    return Qwen3TTSModel(model, processor, model.generate_config)


def load_qwen(model_dir, device):
    import torch

    model_dir = Path(model_dir).resolve()
    validate_qwen_assets(model_dir)
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", MODELSCOPE_OFFLINE="1")
    from qwen_tts import Qwen3TTSModel

    dtype = torch.bfloat16 if device.startswith("cuda") else torch.float32
    def load():
        if is_packed(model_dir):
            model = load_packed_qwen(model_dir, device, dtype)
        else:
            model = Qwen3TTSModel.from_pretrained(
                str(model_dir), device_map=device, dtype=dtype, attn_implementation="sdpa")

        if device.startswith("cuda") and os.getenv("LIGHTDUBBER_TTS_CUDA_GRAPH") == "1":
            from stages.speech.codec_graph import optimize_talker
            optimize_talker(model.model.talker)

        @lru_cache(maxsize=16)
        def prompt(path, text, x_vector_only, mtime_ns, size):
            return model.create_voice_clone_prompt(ref_audio=path, ref_text=text,
                                                   x_vector_only_mode=x_vector_only)[0]

        model.dubbing_reference = prompt
        return model

    return get(("qwen3tts", str(model_dir), device, str(dtype), "sdpa"), load)


class QwenSpeechModel:
    """Local reference-conditioned Qwen3-TTS in its dedicated interpreter."""

    def __init__(self, config):
        self.config = config
        self.name = str(Path(config.tts_model).resolve())
        self.reference_mode = "x_vector_only" if config.qwen_x_vector_only_mode else "in_context"
        self.identity = {"backend": "qwen3tts", "model": self.name,
                         "files": [signature(path) for path in validate_qwen_assets(self.name)],
                         "reference_mode": self.reference_mode, "device": config.device,
                         "sampling_policy": "qwen_length_batch_v2", "batch_size": 4}

    def generate(self, request_path):
        request_path = Path(request_path)
        request = read_json(request_path)
        # Each microbatch is a separate dispatch, so another video can use the GPU
        # between takes. Group membership includes completed rows for exact resume.
        targets = set(request.get("target_paths", ()))
        generation = snapshot(os.getenv("DUB_STAGE_LOG"))
        step = "retake" if generation.get("step") == "retake" else "tts"
        selected = [r for r in request["rows"] if not targets or r["path"] in targets]
        for indices in qwen_batches(request):
            if not any(pending_qwen(request["rows"][index], targets) for index in indices):
                continue
            started = time.perf_counter()
            try:
                call_function(self.config.tts_python, "stages.speech.model", "qwen_worker",
                              {"request_path": str(request_path), "row_indices": indices},
                              env={**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}, check=True)
                publish(step, sum(Path(row["path"]).is_file() for row in selected), len(selected))
            finally:
                record_timing(request_path.parent, "qwen_microbatch", time.perf_counter() - started, len(indices))


class APISpeechModel:
    """Remote preset-voice synthesis; reference audio is used only for loudness."""

    def __init__(self, config):
        self.config = config
        self.name = config.tts_model
        self.reference_mode = "preset_voice"
        self.identity = {"backend": "openai_compatible", "model": self.name,
                         "url": config.tts_url.rstrip("/"), "voice": config.tts_voice,
                         "api_key_env": config.tts_api_key_env}

    def generate(self, request_path):
        request = json.loads(Path(request_path).read_text())
        client = SpeechSynthesizer(self.config.tts_url, self.name, self.config.tts_voice,
                                   self.config.tts_api_key_env)
        try:
            for done, row in enumerate(request["rows"], 1):
                output = Path(row["path"])
                if output.is_file():
                    continue
                write_api_audio(client(row["text"]), output)
                publish("tts", done, len(request["rows"]))
        finally:
            client.close()


def write_api_audio(content, output):
    audio, rate = sf.read(io.BytesIO(content), dtype="float32", always_2d=True)
    audio = audio.mean(axis=1)
    if not audio.size or not np.isfinite(audio).all():
        raise ValueError("TTS API returned invalid audio")
    temporary = output.with_suffix(".tmp.wav")
    sf.write(temporary, audio, rate, subtype="FLOAT")
    temporary.replace(output)


class LightX2VSpeechModel:
    """Clone each reference once and reuse its speaker ID."""

    locales = {
        "zh": "zh-CN", "en": "en-US", "ja": "ja-JP", "ko": "ko-KR", "de": "de-DE",
        "fr": "fr-FR", "ru": "ru-RU", "pt": "pt-BR", "es": "es-MX", "it": "it-IT", "yue": "zh-HK",
    }

    def __init__(self, config):
        self.name = config.tts_model
        self.reference_mode = "in_context"
        self.identity = {"backend": "lightx2v", "model": self.name, "provider": LIGHTX2V_TTS_MODEL,
                         "url": config.tts_url.rstrip("/"), "api_key_env": config.tts_api_key_env}

    def clone_voice(self, client, cache_dir, reference, text, language):
        settings = {**self.identity, "reference": audio_signature(reference),
                    "reference_text": text, "reference_language": language}
        key = hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()
        cache_path = cache_dir / f"{key}.json"
        if cache_path.is_file():
            return read_json(cache_path)["speaker_id"]

        audio, rate = sf.read(reference, dtype="float32")
        wav = io.BytesIO()
        sf.write(wav, audio, rate, format="WAV", subtype="PCM_16")
        operation_id = hashlib.sha256(f"{cache_dir.resolve()}:{key}".encode()).hexdigest()
        speaker_id = client.clone(reference.name, wav.getvalue(), text, language, idempotency_key=operation_id)
        write_json(cache_path, {"speaker_id": speaker_id})
        return speaker_id

    def generate(self, request_path):
        request = read_json(request_path)
        pending = [row for row in request["rows"] if not Path(row["path"]).is_file()]
        if not pending:
            return
        cache_dir = Path(request["voice_clone_cache_dir"])
        cache_dir.mkdir(parents=True, exist_ok=True)
        target_language = self.locales.get(request["language"], request["language"])
        client = LightX2VSpeechSynthesizer(self.identity["url"], self.identity["api_key_env"])
        speaker_ids = {}
        try:
            for done, row in enumerate(pending, 1):
                reference = Path(row["reference"])
                text = row.get("reference_text", "")
                locale = self.locales[row.get("reference_language") or request["source_language"]]
                key = (reference, text, locale)
                if key not in speaker_ids:
                    speaker_ids[key] = self.clone_voice(client, cache_dir, *key)
                output = Path(row["path"])
                write_api_audio(client(row["text"], speaker_ids[key], target_language), output)
                publish("tts", done, len(pending))
        finally:
            client.close()


def create_speech_model(config):
    if getattr(config, "dubbing_adapter", ""):
        return import_module(config.dubbing_adapter).SpeechModel(config)
    backends = {"qwen3tts": QwenSpeechModel, "openai_compatible": APISpeechModel, "lightx2v": LightX2VSpeechModel}
    return backends[config.tts_backend](config)


def synthesis_metadata_path(path):
    return Path(path).with_suffix(".generation.json")


def qwen_batches(request, batch_size=4):
    """Keep similar-length takes together, including completed rows for deterministic resume."""
    rows = request["rows"]
    indices = sorted(range(len(rows)), key=lambda i: (rows[i]["max_generation_seconds"], len(rows[i]["text"])))
    return [indices[start:start + batch_size] for start in range(0, len(indices), batch_size)]


def qwen_resume_request(path, request):
    """Rebuild a missing take with its original sampling peers when their references still match."""
    if not path.is_file():
        return request
    previous = read_json(path)
    if any(request[key] != previous.get(key) for key in ("model", "language", "device")):
        return request
    by_path = {row["path"]: row for row in previous["rows"]}
    if any(by_path.get(row["path"]) != row for row in request["rows"]):
        return request
    targets = {row["path"] for row in request["rows"]}
    if targets == by_path.keys():
        return {**request, "rows": previous["rows"]}
    # A peer's reference can have been replaced during a resumed job. Reuse only
    # groups for which the original conditioning is still available.
    checked = {}
    for indices in qwen_batches(previous):
        group = [previous["rows"][i] for i in indices]
        if any(row["path"] in targets for row in group):
            for row in group:
                if row["path"] in targets:
                    continue
                ref = row["reference"]
                if ref not in checked:
                    checked[ref] = audio_signature(ref) if Path(ref).is_file() else None
                if not checked[ref] or checked[ref] != row.get("reference_signature"):
                    return request
    return {**request, "rows": previous["rows"], "target_paths": sorted(targets)}


@contextmanager
def qwen_token_limits(talker, limits):
    """Apply per-row EOS through the native HF sampler inside Qwen's voice-clone API."""
    longest = max(limits)
    stop_rows = defaultdict(list)
    for index, limit in enumerate(limits):
        if limit < longest:
            stop_rows[limit - 1].append(index)
    if not stop_rows:
        yield
        return

    eos = talker.config.codec_eos_token_id

    def force_eos(input_ids, scores):
        # Qwen passes only inputs_embeds to generate, so input_ids contains only sampled codes.
        rows = stop_rows.get(input_ids.shape[-1])
        if rows:
            scores[rows] = -float("inf")
            scores[rows, eos] = 0
        return scores

    # Qwen drops custom logits processors at its outer generate() call. The resident
    # worker executes one microbatch at a time on this talker instance.
    generate = talker.generate
    talker.generate = partial(generate, logits_processor=[force_eos])
    try:
        yield
    finally:
        talker.generate = generate


def pending_qwen(row, targets):
    if (targets and row["path"] not in targets) or Path(row["path"]).is_file():
        return False
    metadata = synthesis_metadata_path(row["path"])
    return not metadata.exists() or read_json(metadata)["valid"]


def qwen_worker(request_path, row_indices=None, batch_size=4):
    import torch

    request = read_json(request_path)
    targets = set(request.get("target_paths", ()))
    batches = [row_indices] if row_indices is not None else qwen_batches(request, batch_size)
    batches = [indices for indices in batches if any(pending_qwen(request["rows"][i], targets) for i in indices)]
    if not batches:
        return
    model = load_qwen(request["model"], request["device"])
    codec = model.model.speech_tokenizer.model
    frame_rate = codec.config.output_sample_rate / codec.decode_upsample_rate
    for indices in batches:
        rows = [request["rows"][i] for i in indices]
        # Prefill produces no codec frame and consumes the first generation step.
        limits = [math.ceil(row["max_generation_seconds"] * frame_rate) + 1 for row in rows]
        conditioning = [{key: row.get(key) for key in ("seed", "text", "reference", "reference_text", "x_vector_only_mode")}
                        for row in rows]
        batch_key = hashlib.sha256(json.dumps(conditioning, sort_keys=True).encode()).hexdigest()
        seed = rows[0]["seed"] if len(rows) == 1 else int(batch_key[:8], 16)
        random.seed(seed)
        np.random.seed(seed)
        torch.manual_seed(seed)
        started = time.perf_counter()
        prompts = []
        for row in rows:
            ref = Path(row["reference"])
            info = ref.stat()
            prompts.append(model.dubbing_reference(str(ref.resolve()), row.get("reference_text", ""),
                                                   row.get("x_vector_only_mode", True), info.st_mtime_ns, info.st_size))
        with qwen_token_limits(model.model.talker, limits):
            audio, rate = model.generate_voice_clone(
                text=[row["text"] for row in rows], language=DUBBING_LANGUAGES[request["language"]],
                voice_clone_prompt=prompts, max_new_tokens=max(limits),
            )
        elapsed = time.perf_counter() - started
        if len(audio) != len(rows):
            raise ValueError("Qwen3-TTS returned a different batch size")
        for row, waveform, max_tokens in zip(rows, audio, limits):
            if not pending_qwen(row, targets):
                continue
            values = np.asarray(waveform, dtype=np.float32)
            if values.ndim != 1 or not values.size or not np.isfinite(values).all():
                raise ValueError("Qwen3-TTS returned invalid audio")
            hit_limit = len(values) / rate >= (max_tokens - 1) / frame_rate - 1 / rate
            metadata = {"valid": not hit_limit, "max_new_tokens": max_tokens,
                        "max_generation_seconds": row["max_generation_seconds"],
                        "generated_seconds": len(values) / rate, "seed": row["seed"],
                        "batch_seed": seed, "batch_key": batch_key, "batch_size": len(rows),
                        "batch_seconds": elapsed}
            if hit_limit:
                metadata["reason"] = "generation_limit_reached"
            output = Path(row["path"])
            write_json(synthesis_metadata_path(output), metadata)
            if hit_limit:
                print(f"TTS rejected seed={row['seed']}: generation limit reached after {len(values) / rate:.3f}s", flush=True)
                continue
            temporary = output.with_suffix(".tmp.wav")
            sf.write(temporary, values, rate, subtype="FLOAT")
            temporary.replace(output)
        print(f"TTS batch: {len(rows)} utterances in {elapsed:.3f}s", flush=True)
