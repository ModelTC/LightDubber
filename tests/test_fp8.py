import tempfile
import unittest
from pathlib import Path

import torch
from torch import nn
from safetensors.torch import save_file

from stages.checkpoints import FP8_WEIGHTS
from stages.fp8 import FP8Linear, load_packed_model


class SpeechStack(nn.Module):
    def __init__(self):
        super().__init__()
        self.hidden = nn.Linear(64, 128)
        self.head = nn.Linear(128, 8)


class TestLocalFP8(unittest.TestCase):
    def test_requires_supported_device(self):
        with self.assertRaisesRegex(RuntimeError, "8.9"):
            load_packed_model(SpeechStack(), "/unused", "cpu")

    @unittest.skipUnless(torch.cuda.is_available() and torch.cuda.get_device_capability() >= (8, 9), "requires FP8 GPU")
    def test_standalone_checkpoint(self):
        torch.manual_seed(5)
        original = SpeechStack().to(dtype=torch.bfloat16).eval()
        stored = original.state_dict()
        for name, module in original.named_children():
            values = module.weight.detach().float()
            scale = (values.abs().amax(dim=1, keepdim=True) / 448).clamp_min(1e-12)
            stored[name + ".weight"] = (values / scale).clamp(-448, 448).to(torch.float8_e4m3fn)
            stored[name + ".scale"] = scale
        with tempfile.TemporaryDirectory() as root, torch.inference_mode():
            save_file(stored, str(Path(root) / FP8_WEIGHTS), metadata={"format": "pt", "lightdubber": "fp8-v1"})
            loaded = load_packed_model(SpeechStack(), root, "cuda")
            for name, module in original.to("cuda").named_children():
                quantized = loaded.get_submodule(name)
                self.assertIsInstance(quantized, FP8Linear)
                for shape in ((1, 1), (2, 17)):
                    x = torch.randn((*shape, module.in_features), dtype=torch.bfloat16, device="cuda")
                    expected = module(x)
                    actual = quantized(x)
                    self.assertEqual(actual.shape, expected.shape)
                    self.assertEqual(actual.dtype, expected.dtype)
                    self.assertLess((actual - expected).float().norm() / expected.float().norm(), .09)
