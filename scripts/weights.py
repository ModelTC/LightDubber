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


def check_weights(root, local=True, *, verify=False):
    problems = []
    for name, (size, checksum) in json.loads(CHECKSUMS.read_text()).items():
        if not local and name.startswith(("Qwen3.5-9B/", "Qwen3-TTS-")):
            continue
        path = root / name
        if not path.is_file():
            problems.append(name)
        elif path.stat().st_size != size or (verify and sha256(path) != checksum):
            problems.append(f"{name} (corrupt, move it aside before retrying)")
    return problems
