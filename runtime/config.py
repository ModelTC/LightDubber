"""Backend selection and path normalization at the application boundary."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "config.example.json"

LIGHTX2V_TTS_MODEL = "fish_s2"
PYTHON_KEYS = ("python", "video_python", "audio_python", "speech_python", "vision_python", "identity_python",
               "separation_python", "tts_python")
MODEL_PATH_KEYS = ("models_dir", "s3fd_model", "loconet_model", "grounding_model",
                   "sam_audio_model", "sam_audio_text_encoder", "asr_model", "alignment_model",
                   "diar_model", "identity_model", "landmarker_model")
BACKEND_DEFAULTS = {"translation_backend": "lightllm", "translation_api_key_env": "LIGHTDUBBER_LLM_API_KEY",
                    "tts_backend": "qwen3tts", "tts_url": "", "tts_api_key_env": "LIGHTDUBBER_TTS_API_KEY",
                    "tts_voice": "alloy", "output_mode": "dubbing"}


def tbdub_endpoints(config):
    """Read the replica list or the single endpoint from an existing configuration."""
    if "tbdub_urls" not in config:
        return [config["tbdub_url"]]
    urls = config["tbdub_urls"]
    if not isinstance(urls, list) or not urls or not all(isinstance(url, str) and url.strip() for url in urls):
        raise ValueError("tbdub_urls must be a non-empty list of LightX2V service URLs")
    return urls


def normalize_config(config):
    if any(key in config for key in ("translation_api_key", "tts_api_key")):
        raise ValueError("Store API keys in environment variables; configure translation_api_key_env or tts_api_key_env")
    defaults = BACKEND_DEFAULTS
    if config.get("tts_backend") == "lightx2v":
        defaults = {**defaults, "tts_url": "https://x2v.light-ai.top", "tts_api_key_env": "LIGHTX2V_API_KEY",
                    "tts_model": LIGHTX2V_TTS_MODEL}
        if config.get("tts_model", LIGHTX2V_TTS_MODEL) != LIGHTX2V_TTS_MODEL:
            raise ValueError(f"LightX2V TTS supports {LIGHTX2V_TTS_MODEL}; remove or correct tts_model")
    config = {**defaults, **config}
    config.pop("s3fd_repo", None)
    config.pop("transition_seconds", None)  # Older configurations supplied a time fade for paste-back.
    config.pop("duration_fit", None)  # Older configurations used a separate API timing path.
    for key in PYTHON_KEYS:
        config.setdefault(key, config["python"])
        config[key] = str((ROOT / config[key]).absolute())
    if config.get("dubbing_adapter"):
        config.update(translation_backend="adapter", translation_model=config["dubbing_adapter"],
                      translation_url="", translation_api_key_env="", translation_options={})
    elif config["translation_backend"] not in ("lightllm", "vllm", "openai_compatible"):
        raise ValueError(f"Unsupported translation backend: {config['translation_backend']}")
    if config["tts_backend"] not in ("qwen3tts", "openai_compatible", "lightx2v"):
        raise ValueError(f"Unsupported TTS backend: {config['tts_backend']}")
    if config["tts_backend"] != "qwen3tts" and not config["tts_url"]:
        raise ValueError("tts_url is required for the selected TTS API backend")
    path_keys = (*MODEL_PATH_KEYS, "tts_model") if config["tts_backend"] == "qwen3tts" else MODEL_PATH_KEYS
    for key in path_keys:
        if config.get(key):
            config[key] = str((ROOT / config[key]).resolve())
    return config


def load_config(path):
    return normalize_config(json.loads(Path(path).read_text()))
