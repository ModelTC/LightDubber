"""Files that identify a standalone LightDubber FP8 checkpoint."""
from pathlib import Path

FP8_MANIFEST = "lightdubber_fp8.json"
FP8_WEIGHTS = "model.safetensors"


def is_packed(model_dir):
    return (Path(model_dir) / FP8_MANIFEST).is_file()


def sam_weights(model_dir):
    return Path(model_dir) / (FP8_WEIGHTS if is_packed(model_dir) else "checkpoint.pt")
