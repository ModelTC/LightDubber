"""Preflight the single-GPU launch using the installed pipeline environment."""

import os
import shutil
import sys
from pathlib import Path

from scripts.serve import ROOT, check_ports, replicas
from web.store import Settings


def check(backend):
    import torch

    if not torch.cuda.is_available():
        sys.exit(f"Cannot open GPU {os.environ['DUB_GPUS']}. Check nvidia-smi and --gpu.")
    print("GPU:", torch.cuda.get_device_name(0))
    _, http, metrics = replicas()[0]
    ports = [int(os.getenv("PORT", "18320")), http, metrics]
    if backend == "local":
        ports.append(int(os.getenv("TRANSLATION_PORT", "18440")))
    check_ports(ports)

    root = Path(os.getenv("DUB_RUN_ROOT", ROOT / "outputs"))
    settings = Settings(data_dir=Path(os.getenv("DUB_DATA_DIR", root / backend / "data")))
    disk = next(p for p in (settings.data_dir, *settings.data_dir.parents) if p.exists())
    required = settings.min_free_bytes + settings.max_upload_bytes
    if shutil.disk_usage(disk).free < required:
        sys.exit(f"Uploads need {required / 2**30:g} GiB free on {disk}. Set DUB_RUN_ROOT to a larger volume.")
    print(f"Checks passed. Start with ./lightdubber start --backend {backend} --gpu {settings.gpus[0]}")


if __name__ == "__main__":
    try:
        check(sys.argv[1])
    except (OSError, RuntimeError, ValueError) as error:
        sys.exit(str(error))
