"""FP8 linear projections for the local speech transformers on Ada and Hopper GPUs."""

from pathlib import Path

import torch
from safetensors import safe_open
from torch import nn

from stages.checkpoints import FP8_WEIGHTS


def quantize_tensor(values, dim=None):
    values = values.float()
    scale = (values.abs().amax(dim=dim, keepdim=dim is not None) / 448.0).clamp_min(1e-12)
    return (values / scale).clamp(-448.0, 448.0).to(torch.float8_e4m3fn).contiguous(), scale


@torch.library.custom_op("lightdubber::sgl_linear", mutates_args=(), device_types="cuda")
def sgl_linear(x: torch.Tensor, weight: torch.Tensor, scales: torch.Tensor, bias: torch.Tensor | None) -> torch.Tensor:
    import sgl_kernel
    activation = torch.empty_like(x, dtype=torch.float8_e4m3fn)
    a_scales = x.new_empty((x.shape[0], 1), dtype=torch.float32)
    sgl_kernel.sgl_per_token_quant_fp8(x, activation, a_scales)
    return sgl_kernel.fp8_scaled_mm(activation, weight.T, a_scales, scales, x.dtype, bias=bias)


@sgl_linear.register_fake
def _sgl_shape(x, weight, scales, bias):
    return x.new_empty((x.shape[0], weight.shape[0]))


class FP8Linear(nn.Module):
    def __init__(self, layer, weight, scale, use_sgl):
        super().__init__()
        self.in_features, self.out_features = layer.in_features, layer.out_features
        self.register_buffer("weight", weight)
        self.register_buffer("scale", scale)
        self.register_buffer("unit_scale", scale.new_ones(()), persistent=False)
        self.bias = layer.bias
        self.use_sgl = use_sgl
        self.decode_gemv = None

    def enable_asr_decode_kernel(self):
        # These four matrix shapes were measured with a single Qwen3-ASR token on L40S.
        shapes = {(2048, 2048), (2048, 1024), (2048, 6144), (6144, 2048)}
        if ((self.in_features, self.out_features) in shapes
                and torch.cuda.get_device_capability(self.weight.device) == (8, 9)):
            from stages.fp8_gemv import decode_gemv
            self.decode_gemv = decode_gemv

    def forward(self, x):
        matrix = x.reshape(-1, self.in_features).contiguous()
        if self.decode_gemv is not None and matrix.shape[0] == 1 and x.dtype in (torch.bfloat16, torch.float16):
            result = self.decode_gemv(matrix, self.weight, self.scale, self.bias)
        elif self.use_sgl and x.dtype in (torch.bfloat16, torch.float16):
            result = sgl_linear(matrix, self.weight, self.scale, self.bias)
        else:
            values, input_scale = quantize_tensor(matrix)
            result = torch._scaled_mm(values, self.weight.T, scale_a=input_scale, scale_b=self.unit_scale,
                                      out_dtype=torch.float32, use_fast_accum=False)
            result = result * self.scale.T
            if self.bias is not None:
                result = result + self.bias
            result = result.to(x.dtype)
        if result.shape[-1] != self.out_features:
            result = result[:, :self.out_features]
        return result.reshape(*x.shape[:-1], self.out_features)


def pack_fp8_linears(*layers):
    """Join projections of the same activation, retaining the serialized row scales."""
    first = layers[0]
    weight = torch.cat([layer.weight for layer in layers])
    scales = torch.cat([layer.scale for layer in layers])
    combined = nn.Linear(first.in_features, weight.shape[0], bias=False, device="meta")
    if first.bias is not None:
        combined.bias = nn.Parameter(torch.cat([layer.bias for layer in layers]), requires_grad=False)
    return FP8Linear(combined, weight, scales, first.use_sgl)


def load_packed_model(model, directory, device, *, prefix=""):
    """Load one component, retaining the dtype of each serialized tensor."""
    device = torch.device(device)
    if device.type != "cuda" or torch.cuda.get_device_capability(device) < (8, 9):
        raise RuntimeError("FP8 inference requires a CUDA GPU with compute capability 8.9 or newer")
    try:
        import sgl_kernel
    except ImportError:
        sgl_kernel = None
    with safe_open(Path(directory) / FP8_WEIGHTS, framework="pt", device="cpu") as weights:
        metadata = weights.metadata() or {}
        if metadata.get("lightdubber") != "fp8-v1":
            raise ValueError(f"Unrecognized FP8 checkpoint in {directory}")
        state = {}
        for name in weights.keys():
            if not name.startswith(prefix) or not prefix and name.startswith("speech_tokenizer."):
                continue
            state[name.removeprefix(prefix)] = weights.get_tensor(name).to(device)
        for alias, canonical in metadata.items():
            if alias.startswith("alias:") and canonical.removeprefix(prefix) in state:
                state[alias[6:].removeprefix(prefix)] = state[canonical.removeprefix(prefix)]
    count = 0
    for name, layer in list(model.named_modules()):
        weight = state.get(name + ".weight")
        if weight is None or weight.dtype != torch.float8_e4m3fn:
            continue
        scale = state[name + ".scale"]
        if (type(layer) is not nn.Linear or layer.weight.shape != weight.shape
                or scale.dtype != torch.float32 or scale.shape != (weight.shape[0], 1)):
            raise ValueError(f"Invalid packed FP8 projection {name} in {directory}")
        # CUTLASS requires complete output tiles, including the 8-speaker head.
        padding = -weight.shape[0] % 16
        if padding:
            weight = state[name + ".weight"] = torch.cat((weight, weight.new_zeros(padding, weight.shape[1])))
            scale = state[name + ".scale"] = torch.cat((scale, scale.new_ones(padding, 1)))
            if layer.bias is not None:
                bias = state[name + ".bias"]
                state[name + ".bias"] = torch.cat((bias, bias.new_zeros(padding)))
                layer.bias = nn.Parameter(torch.empty(weight.shape[0], device="meta"), requires_grad=False)
        model.set_submodule(name, FP8Linear(layer, weight, scale, sgl_kernel is not None))
        count += 1
    nn.Module.load_state_dict(model, state, strict=True, assign=True)
    print(f"Loaded {count} FP8 projections from {directory}, "
          f"half-precision backend={'SGL' if sgl_kernel else 'torch._scaled_mm'}", flush=True)
    return model.to(device).eval()
