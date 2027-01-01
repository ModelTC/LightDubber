"""Process-local model ownership for an explicitly enabled resident worker."""

import os
import time
from contextlib import contextmanager
from threading import RLock

from runtime.progress import loading

_enabled = False
_models = {}
_loads = {}
_lock = RLock()


def enable():
    global _enabled
    with _lock:
        _enabled = True


def is_enabled():
    return _enabled


def get(key, loader):
    if not _enabled:
        return loader()
    with _lock:
        if key not in _models:
            with loading("load_tts" if key[0] == "qwen3tts" else "load"):
                _models[key] = loader()
            _loads[key] = _loads.get(key, 0) + 1
        return _models[key]


def info():
    with _lock:
        return {"enabled": _enabled, "model_count": len(_models), "load_count": sum(_loads.values()),
                "models": [{"key": list(key), "loads": _loads[key]} for key in _models]}


@contextmanager
def sam_device(model, device):
    path = os.getenv("DUB_VRAM_LOCK")
    if not path or not device.startswith("cuda"):
        yield
        return

    import fcntl
    import torch

    # Keep the ASR decoder and its CUDA graph at their original addresses.
    parked = []
    for key, value in _models.items():
        if key[0] == "qwen3_asr":
            parked.append(value[0].model.audio_tower)
        elif key[0] == "qwen3_aligner":
            parked.append(value[0])

    def move(modules, target):
        for module in modules:
            module.to(target, non_blocking=True)
        torch.cuda.synchronize(device)
        torch.cuda.empty_cache()

    with open(path, "a") as lock:
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(0.1)
        else:
            raise TimeoutError(f"Timed out waiting for VRAM lock {lock.name}")
        try:
            move(parked, "cpu")
            model.transformer.to(device, non_blocking=True)
            yield
        finally:
            move([model.transformer], "cpu")
            move(parked, device)
