"""Describe the configured pipeline in the classic web interface and job reports."""

from pathlib import Path

from stages.speech.model import validate_qwen_assets

PROFILE_ID = "modern"
PROFILE_LABEL = "视频翻译"


def model_list(config):
    translation = {"lightllm": "LightLLM", "vllm": "vLLM", "openai_compatible": "API"}[config["translation_backend"]]
    tts = {"qwen3tts": "Qwen3-TTS 1.7B Base", "lightx2v": "Fish Audio S2 Pro · LightX2V API",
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
        has_weights = any(any(path.glob(pattern)) for pattern in ("*.safetensors", "*.bin", "*.pth"))
        if not (path / "config.json").is_file() or not has_weights:
            missing.append(label)
    sam = Path(config["sam_audio_model"])
    if not all((sam / name).is_file() for name in ("config.json", "checkpoint.pt")):
        missing.append("SAM-Audio")
    text_encoder = Path(config["sam_audio_text_encoder"])
    if (not (text_encoder / "config.json").is_file() or
            not any((text_encoder / name).is_file() for name in ("model.safetensors", "pytorch_model.bin")) or
            not any((text_encoder / name).is_file() for name in ("tokenizer.json", "spiece.model"))):
        missing.append("SAM 文本编码器")
    if config["tts_backend"] == "qwen3tts":
        try:
            validate_qwen_assets(Path(config["tts_model"]))
        except FileNotFoundError:
            missing.append("Qwen3-TTS 1.7B Base")
    return {"id": PROFILE_ID, "label": PROFILE_LABEL, "models": model_list(config), "available": not missing,
            "reason": "尚未就绪：" + "、".join(missing) if missing else ""}


def job_models(state, active_profile):
    config = state.get("request", {}).get("config")
    return model_list(config) if config else active_profile["models"]
