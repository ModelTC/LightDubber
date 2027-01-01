"""Languages supported by source alignment and local dubbing."""

import json
from functools import lru_cache
from pathlib import Path


DUBBING_LANGUAGES = {
    "zh": "Chinese",
    "en": "English",
    "ja": "Japanese",
    "ko": "Korean",
    "de": "German",
    "fr": "French",
    "ru": "Russian",
    "pt": "Portuguese",
    "es": "Spanish",
    "it": "Italian",
}

SOURCE_LANGUAGES = {**DUBBING_LANGUAGES, "yue": "Cantonese"}
_CATALOG_PATH = Path(__file__).resolve().parents[1] / "configs" / "cloud_target_languages.json"


@lru_cache(maxsize=1)
def _cloud_targets():
    return json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))


def target_languages(backend):
    return _cloud_targets() if backend == "lightx2v" else DUBBING_LANGUAGES


def language_name(code):
    if code in SOURCE_LANGUAGES:
        return SOURCE_LANGUAGES[code]
    return _cloud_targets()[code]


LANGUAGE_LABELS = {
    "zh": "中文",
    "en": "英语",
    "ja": "日语",
    "ko": "韩语",
    "de": "德语",
    "fr": "法语",
    "ru": "俄语",
    "pt": "葡萄牙语",
    "es": "西班牙语",
    "it": "意大利语",
    "yue": "粤语",
}
