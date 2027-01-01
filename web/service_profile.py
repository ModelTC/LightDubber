"""Describe the configured pipeline in the classic web interface and job reports."""

import os
from pathlib import Path

from stages.checkpoints import FP8_WEIGHTS, is_packed, sam_weights

PROFILE_ID = "modern"
PROFILE_LABEL = "视频翻译"


def model_list(config):
    translation = {"lightllm": "LightLLM", "vllm": "vLLM", "openai_compatible": "API",
                   "adapter": "Adapter"}[config["translation_backend"]]
    tts = {"qwen3tts": "Qwen3-TTS 1.7B Base", "lightx2v": "LightX2V API",
           "openai_compatible": f"{config['tts_model']} · API"}[config["tts_backend"]]
    return [{"stage": stage, "name": name} for stage, name in (
        ("原文识别", "Qwen3-ASR-1.7B"), ("词时间", "Qwen3-ForcedAligner-0.6B"),
        ("说话人", "Nemotron 3"), ("发言定位", "UniTalk-LoCoNet"), ("对白分离", "SAM-Audio Large-TV"),
        ("翻译", f"{config['translation_model']} · {translation}"), ("配音", tts), ("口型", "TBDub Student · LightX2V"),
    )]


def service_profile(config):
    missing = []
    for key, label in (("asr_model", "Qwen3-ASR"), ("alignment_model", "Qwen3 对齐器"),
                       ("diar_model", "Nemotron 3")):
        path = Path(config[key])
        if is_packed(path):
            has_weights = (path / FP8_WEIGHTS).is_file()
        else:
            has_weights = any(file.is_file() for pattern in ("*.safetensors", "*.bin", "*.pth") for file in path.glob(pattern))
        if not (path / "config.json").is_file() or not has_weights:
            missing.append(label)
    sam = Path(config["sam_audio_model"])
    if not (sam / "config.json").is_file() or not sam_weights(sam).is_file():
        missing.append("SAM-Audio")
    text_encoder = Path(config["sam_audio_text_encoder"])
    has_t5_weights = is_packed(sam) or any((text_encoder / name).is_file() for name in ("model.safetensors", "pytorch_model.bin"))
    if (not (text_encoder / "config.json").is_file() or not has_t5_weights or
            not any((text_encoder / name).is_file() for name in ("tokenizer.json", "spiece.model"))):
        missing.append("SAM 文本编码器")
    if config["tts_backend"] == "qwen3tts":
        from stages.speech.model import validate_qwen_assets
        try:
            validate_qwen_assets(Path(config["tts_model"]))
        except FileNotFoundError:
            missing.append("Qwen3-TTS 1.7B Base")
    translation = Path(config["translation_model"]).name
    if translation == "qwen35-dubbing" and config["translation_backend"] in ("lightllm", "vllm"):
        translation = Path(os.getenv("TRANSLATION_MODEL_PATH") or "Qwen3.5-9B").name
    tts = "LightX2V API" if config["tts_backend"] == "lightx2v" else Path(config["tts_model"]).name
    if tts == "Qwen3-TTS-12Hz-1.7B-Base":
        tts = "Qwen3-TTS"
    return {"id": PROFILE_ID, "label": PROFILE_LABEL, "models": model_list(config),
            "dubbing_models": [translation, tts],
            "available": not missing,
            "reason": "尚未就绪：" + "、".join(missing) if missing else ""}


def job_models(state, active_profile, output_mode="dubbing"):
    if output_mode == "lipsync":
        return [{"stage": "人脸跟踪", "name": "S3FD"}, {"stage": "口型", "name": "TBDub Student · LightX2V"}]
    config = state.get("request", {}).get("config")
    models = model_list(config) if config else active_profile["models"]
    if output_mode == "subtitles":  # Historical jobs ran only the recognition and translation stages.
        return [model for model in models if model["stage"] in ("原文识别", "词时间", "说话人", "翻译")]
    return models
