"""Fused Qwen3-TTS talker layers and CUDA graphs for its residual codebooks."""

import torch
from torch import nn
from transformers import DynamicCache
from transformers.generation.utils import GenerateDecoderOnlyOutput

from stages.fp8 import FP8Linear, pack_fp8_linears


class _PackedMLP(nn.Module):
    def __init__(self, mlp):
        super().__init__()
        gate, up = mlp.gate_proj, mlp.up_proj
        if isinstance(gate, FP8Linear):
            combined = pack_fp8_linears(gate, up)
        else:
            weight = torch.cat((gate.weight, up.weight), dim=0)
            combined = nn.Linear(gate.in_features, weight.shape[0], bias=False, device="meta")
            combined.weight = nn.Parameter(weight, requires_grad=False)
        self.gate_up_proj = combined
        self.down_proj = mlp.down_proj

    def forward(self, x):
        from sgl_kernel import silu_and_mul

        return self.down_proj(silu_and_mul(self.gate_up_proj(x)))


class _RMSNorm(nn.Module):
    def __init__(self, norm):
        super().__init__()
        self.weight = norm.weight
        self.eps = norm.variance_epsilon

    def forward(self, x):
        from sgl_kernel import rmsnorm

        flat = x.reshape(-1, x.shape[-1]).contiguous()
        return rmsnorm(flat, self.weight, self.eps).reshape_as(x)


def _decode(predictor, embeddings, steps, temperature, top_k):
    cache = DynamicCache()
    ids = []
    for step in range(steps):
        if step:
            embeddings = predictor.get_input_embeddings()[step - 1](ids[-1])
        hidden = predictor.model(inputs_embeds=predictor.small_to_mtp_projection(embeddings),
                                 past_key_values=cache, use_cache=True,
                                 attention_mask={"full_attention": None}).last_hidden_state
        logits = predictor.lm_head[step](hidden[:, -1]).float()
        logits = logits / temperature
        cutoff = logits.topk(top_k, dim=-1).values[:, -1:]
        logits = logits.masked_fill(logits < cutoff, -torch.inf)
        ids.append(torch.multinomial(logits.softmax(-1), 1))
    return torch.cat(ids, dim=-1)


def enable_codec_graph(predictor):
    """Accelerate the private 15-code call made by Qwen's talker in voice cloning."""
    native_generate = predictor.generate
    graphs = {}
    steps = predictor.config.num_code_groups - 1
    options = dict(max_new_tokens=steps, do_sample=True, top_p=1.0, top_k=50,
                   temperature=0.9, output_hidden_states=True, return_dict_in_generate=True)
    expected = options.keys() | {"inputs_embeds"}

    @torch.inference_mode()
    def generate(*args, **kwargs):
        embeddings = kwargs.get("inputs_embeds")
        if (args or not isinstance(embeddings, torch.Tensor)
                or kwargs.keys() != expected
                or any(kwargs[k] != value for k, value in options.items())
                or embeddings.ndim != 3 or embeddings.shape[1] != 2 or not 1 <= embeddings.shape[0] <= 4):
            return native_generate(*args, **kwargs)
        key = embeddings.shape[0]
        if key not in graphs:
            static = embeddings.clone()
            # Warm the kernels outside capture. Graph setup must not consume the request's random stream.
            with torch.cuda.device(embeddings.device), torch.random.fork_rng(devices=[embeddings.device]):
                _decode(predictor, static, steps, kwargs["temperature"], kwargs["top_k"])
                graph = torch.cuda.CUDAGraph()
                with torch.cuda.graph(graph):
                    tokens = _decode(predictor, static, steps, kwargs["temperature"], kwargs["top_k"])
            graphs[key] = static, graph, tokens
        static, graph, tokens = graphs[key]
        static.copy_(embeddings)
        graph.replay()
        return GenerateDecoderOnlyOutput(sequences=tokens.clone())

    predictor.generate = generate


def optimize_talker(talker):
    from qwen_tts.core.models.modeling_qwen3_tts import Qwen3TTSRMSNorm, Qwen3TTSTalkerTextMLP

    try:
        import sgl_kernel
    except ImportError:
        sgl_kernel = None
    if sgl_kernel is not None:
        for name, module in list(talker.named_modules()):
            if isinstance(module, Qwen3TTSTalkerTextMLP) and module.config.hidden_act == "silu":
                talker.set_submodule(name, _PackedMLP(module))
            elif isinstance(module, Qwen3TTSRMSNorm):
                talker.set_submodule(name, _RMSNorm(module))
    if not talker.code_predictor.model.has_sliding_layers:
        enable_codec_graph(talker.code_predictor)
