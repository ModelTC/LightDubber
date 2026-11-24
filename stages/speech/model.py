"""Translation prompts and local/API speech model adapters."""

import hashlib
import io
import json
import math
import os
import random
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import soundfile as sf

from runtime.clients import LightX2VSpeechSynthesizer, SpeechSynthesizer
from runtime.execution import call_function
from runtime.languages import LANGUAGES
from runtime.models import get
from runtime.utils import file_signature as signature
from runtime.utils import read_json, write_json
from stages.speech.utils import audio_signature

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
    return "\n".join(f"{item['id']} ({item['speaker_id']}): {item['text'][:160]}"
                     for item in neighbors if item["id"] != record["id"])


def validate_qwen_assets(model_dir):
    for name in QWEN_TTS_FILES:
        if not (Path(model_dir) / name).is_file():
            raise FileNotFoundError(Path(model_dir) / name)


def load_qwen(model_dir, device):
    import torch

    model_dir = Path(model_dir).resolve()
    validate_qwen_assets(model_dir)
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", MODELSCOPE_OFFLINE="1")
    from qwen_tts import Qwen3TTSModel

    dtype = torch.bfloat16 if device.startswith("cuda") else torch.float32
    return get(("qwen3tts", str(model_dir), device, str(dtype), "sdpa"),
               lambda: Qwen3TTSModel.from_pretrained(
                   str(model_dir), device_map=device, dtype=dtype, attn_implementation="sdpa"))


class QwenSpeechModel:
    """Local reference-conditioned Qwen3-TTS in its dedicated interpreter."""

    def __init__(self, config):
        self.config = config
        self.name = str(Path(config.tts_model).resolve())
        self.reference_mode = "x_vector_only" if config.qwen_x_vector_only_mode else "in_context"
        self.identity = {"backend": "qwen3tts", "model": self.name,
                         "files": [signature(Path(self.name) / name) for name in QWEN_TTS_FILES],
                         "reference_mode": self.reference_mode, "device": config.device,
                         "sampling_policy": "qwen_native_batch_v1", "batch_size": 4}

    def generate(self, request_path):
        request = read_json(request_path)
        # Each microbatch is a separate dispatch, so another video can use the GPU
        # between takes. Group membership includes completed rows for exact resume.
        for indices in qwen_batches(request):
            call_function(self.config.tts_python, "stages.speech.model", "qwen_worker",
                          {"request_path": str(request_path), "row_indices": indices},
                          env={**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}, check=True)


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
            for row in request["rows"]:
                output = Path(row["path"])
                if output.is_file():
                    continue
                write_api_audio(client(row["text"]), output)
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
    """Clone each reference once per job and reuse its remote speaker ID."""

    def __init__(self, config):
        self.name = config.tts_model
        self.reference_mode = "in_context"
        self.identity = {"backend": "lightx2v", "model": self.name, "provider": "fish_s2",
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
        speaker_id = client.clone(reference.name, wav.getvalue(), text, language)
        write_json(cache_path, {"speaker_id": speaker_id})
        return speaker_id

    def generate(self, request_path):
        request = read_json(request_path)
        pending = [row for row in request["rows"] if not Path(row["path"]).is_file()]
        if not pending:
            return
        cache_dir = Path(request["voice_clone_cache_dir"])
        cache_dir.mkdir(parents=True, exist_ok=True)
        reference_locales = {
            "zh": "zh-CN", "en": "en-US", "ja": "ja-JP", "ko": "ko-KR", "de": "de-DE",
            "fr": "fr-FR", "ru": "ru-RU", "pt": "pt-BR", "es": "es-MX", "it": "it-IT",
        }
        target_language = {"zh": "ZH_CN", "en": "EN_US"}.get(request["language"])
        client = LightX2VSpeechSynthesizer(self.identity["url"], self.identity["api_key_env"])
        speaker_ids = {}
        try:
            for row in pending:
                reference = Path(row["reference"])
                text = row.get("reference_text", "")
                locale = reference_locales[row.get("reference_language") or request["source_language"]]
                key = (reference, text, locale)
                if key not in speaker_ids:
                    speaker_ids[key] = self.clone_voice(client, cache_dir, *key)
                output = Path(row["path"])
                write_api_audio(client(row["text"], speaker_ids[key], target_language), output)
        finally:
            client.close()


def create_speech_model(config):
    backends = {"qwen3tts": QwenSpeechModel, "openai_compatible": APISpeechModel, "lightx2v": LightX2VSpeechModel}
    return backends[config.tts_backend](config)


def synthesis_metadata_path(path):
    return Path(path).with_suffix(".generation.json")


def qwen_generation_budget(model_dir, seconds):
    """Convert wall-clock audio duration to this checkpoint's codec frame budget."""
    codec = read_json(Path(model_dir) / "speech_tokenizer" / "config.json")
    frame_rate = codec["output_sample_rate"] / codec["decode_upsample_rate"]
    # The first autoregressive step has no decoded code frame; reserve it separately.
    return math.ceil(seconds * frame_rate) + 1, frame_rate


def qwen_batches(request, batch_size=4):
    """Equal token limits avoid extending short-line generation budgets."""
    groups = defaultdict(list)
    for index, row in enumerate(request["rows"]):
        limit, _ = qwen_generation_budget(request["model"], row["max_generation_seconds"])
        groups[limit].append(index)
    return [indices[start:start + batch_size] for indices in groups.values()
            for start in range(0, len(indices), batch_size)]


def pending_qwen(row):
    if Path(row["path"]).is_file():
        return False
    metadata = synthesis_metadata_path(row["path"])
    return not metadata.exists() or read_json(metadata)["valid"]


def qwen_worker(request_path, row_indices=None, batch_size=4):
    import torch

    request = read_json(request_path)
    batches = [row_indices] if row_indices is not None else qwen_batches(request, batch_size)
    batches = [indices for indices in batches if any(pending_qwen(request["rows"][i]) for i in indices)]
    if not batches:
        return
    model = load_qwen(request["model"], request["device"])
    for indices in batches:
        rows = [request["rows"][i] for i in indices]
        max_tokens, frame_rate = qwen_generation_budget(request["model"], rows[0]["max_generation_seconds"])
        conditioning = [{key: row.get(key) for key in ("seed", "text", "reference", "reference_text", "x_vector_only_mode")}
                        for row in rows]
        batch_key = hashlib.sha256(json.dumps(conditioning, sort_keys=True).encode()).hexdigest()
        seed = rows[0]["seed"] if len(rows) == 1 else int(batch_key[:8], 16)
        random.seed(seed)
        np.random.seed(seed)
        torch.manual_seed(seed)
        started = time.perf_counter()
        audio, rate = model.generate_voice_clone(
            text=[row["text"] for row in rows], language=LANGUAGES[request["language"]],
            ref_audio=[row["reference"] for row in rows], ref_text=[row.get("reference_text", "") for row in rows],
            x_vector_only_mode=[row.get("x_vector_only_mode", True) for row in rows], max_new_tokens=max_tokens,
        )
        elapsed = time.perf_counter() - started
        if len(audio) != len(rows):
            raise ValueError("Qwen3-TTS returned a different batch size")
        for row, waveform in zip(rows, audio):
            if not pending_qwen(row):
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
