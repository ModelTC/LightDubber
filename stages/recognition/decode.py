"""Greedy CUDA graph decoding for the resident Qwen3-ASR model."""

import os
from threading import Lock

import torch
from transformers import StaticCache


class ASRDecodeGraph:
    def __init__(self, model, capacity=2048, batch_size=1):
        self.model = model
        self.capacity = capacity
        self.batch_size = batch_size
        self.lock = Lock()
        config = model.config.text_config
        self.cache = StaticCache(config=config, max_cache_len=capacity)
        self.cache.early_initialization(batch_size, config.num_key_value_heads, config.head_dim, model.dtype, model.device)
        self.token = torch.zeros((batch_size, 1), dtype=torch.long, device=model.device)
        self.positions = torch.arange(capacity, device=model.device)
        self.left_pad = torch.zeros_like(self.token)
        eos = model.generation_config.eos_token_id
        self.stop_tokens = {eos} if isinstance(eos, int) else set(eos)
        if os.getenv("LIGHTDUBBER_ASR_FP8_GEMV", "1") == "1":
            from stages.fp8 import FP8Linear
            for layer in model.model.language_model.modules():
                if isinstance(layer, FP8Linear):
                    layer.enable_asr_decode_kernel()
        self.graph = torch.cuda.CUDAGraph()
        with torch.cuda.device(model.device), torch.inference_mode():
            for _ in range(2):
                self.step()
            with torch.cuda.graph(self.graph):
                self.next_token = self.step()

    def step(self):
        position = self.cache.get_seq_length()
        mask = (self.positions <= position)
        if self.batch_size > 1:
            mask = mask & (self.positions >= self.left_pad)
        mask = mask.reshape(-1, 1, 1, self.capacity)
        hidden = self.model.model.language_model(input_ids=self.token, attention_mask={"full_attention": mask},
            position_ids=position - self.left_pad, past_key_values=self.cache, use_cache=True).last_hidden_state
        return self.model.lm_head(hidden).argmax(dim=-1)

    def supports(self, inputs, limit):
        ids = inputs["input_ids"]
        return (ids.size(0) == self.batch_size and 0 < limit <= self.capacity - ids.size(1)
                and ("attention_mask" not in inputs or bool(inputs["attention_mask"][:, -1].all())))

    def generate(self, inputs, limit):
        # A graph owns one cache and its static input/output addresses.
        with self.lock, torch.cuda.device(self.model.device):
            self.cache.reset()
            positions = None
            if self.batch_size > 1:
                # The processor left-pads prompts. Physical KV slots stay shared across the batch,
                # while attention and rotary positions use each sample's unpadded prefix.
                mask = inputs["attention_mask"]
                self.left_pad.copy_(mask.size(1) - mask.sum(dim=1, keepdim=True))
                positions = (mask.cumsum(-1) - 1).clamp_min(0)
            logits = self.model(**inputs, position_ids=positions, past_key_values=self.cache, use_cache=True, logits_to_keep=1).logits
            self.token.copy_(logits[:, -1].argmax(dim=-1, keepdim=True))
            # Read several token steps together to avoid a host synchronization after each one.
            history = torch.empty((self.batch_size, 8), dtype=torch.long, device=self.token.device)
            results = [[] for _ in range(self.batch_size)]
            finished = [False] * self.batch_size
            for start in range(0, limit, history.size(1)):
                steps = min(history.size(1), limit - start)
                for i in range(steps):
                    history[:, i:i + 1].copy_(self.token)
                    if start + i + 1 < limit:
                        self.graph.replay()
                        self.token.copy_(self.next_token)
                for row, tokens in enumerate(history[:, :steps].tolist()):
                    for token in tokens:
                        if finished[row]:
                            break
                        results[row].append(token)
                        finished[row] = token in self.stop_tokens
                if all(finished):
                    break
        fill = min(self.stop_tokens)
        width = max(map(len, results))
        return torch.tensor([row + [fill] * (width - len(row)) for row in results], dtype=torch.long)
