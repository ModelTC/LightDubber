"""Check the public checkpoints without importing torch or any download client."""

import hashlib
import json
from pathlib import Path


CHECKSUMS = Path(__file__).resolve().parents[1] / "configs/weights.json"


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def manifest(local=True):
    entries = json.loads(CHECKSUMS.read_text())
    return {name: item for name, item in entries.items()
            if local or not name.startswith(("Qwen3.5-9B/", "Qwen3-TTS-"))}


def check_weights(root, local=True, *, verify=False, progress=None):
    problems = []
    for name, (size, checksum) in manifest(local).items():
        path = root / name
        try:
            if not path.is_file():
                problems.append(name)
            elif path.stat().st_size != size or (verify and sha256(path) != checksum):
                problems.append(f"{name} (wrong size or SHA-256)")
            elif progress:
                progress(name, size)
        except OSError as error:
            problems.append(f"{name} (cannot read: {type(error).__name__})")
    return problems
