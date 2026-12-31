"""Convert the public TBDub Student checkpoint once, without using GPU memory."""

import sys
import tempfile
from pathlib import Path


def convert(source, target):
    import torch
    from safetensors import safe_open
    from safetensors.torch import save_file

    weights = {}
    with safe_open(source, framework="pt", device="cpu") as tensors:
        for key in tensors.keys():
            weight = tensors.get_tensor(key)
            if key.endswith(".weight") and weight.ndim == 2:
                # LightX2V fp8-triton expects a float32 scale per output channel.
                x = weight.float()
                scale = x.abs().amax(-1, keepdim=True).clamp_min_(1e-12).div_(448)
                weight = x.div_(scale).clamp_(-448, 448).to(torch.float8_e4m3fn)
                weights[key + "_scale"] = scale
            weights[key] = weight

    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        temporary = Path(directory) / target.name
        save_file(weights, temporary)
        temporary.replace(target)


if __name__ == "__main__":
    convert(*map(Path, sys.argv[1:]))
