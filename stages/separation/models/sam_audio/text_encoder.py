# Copyright (c) Meta Platforms, Inc. and affiliates. All Rights Reserved

from typing import Tuple

import torch
import transformers

from .config import T5EncoderConfig


class T5TextEncoder(torch.nn.Module):
    def __init__(self, cfg: T5EncoderConfig, *, load_weights=True):
        super().__init__()
        self.model = (transformers.T5EncoderModel.from_pretrained(cfg.name) if load_weights else
                      transformers.T5EncoderModel(transformers.T5Config.from_pretrained(cfg.name)))
        self.tokenizer = transformers.AutoTokenizer.from_pretrained(cfg.name)
        self.pad_mode = cfg.pad_mode
        self.max_length = cfg.max_length

    def enable_fp8_feedforward(self):
        # HF T5 casts hidden states to wo.weight.dtype. An FP8 weight needs
        # the row scales and dynamic activation quantizer inside FP8Linear.
        for block in self.model.encoder.block:
            mlp = block.layer[-1].DenseReluDense
            block.layer[-1].DenseReluDense = torch.nn.Sequential(mlp.wi, mlp.act, mlp.dropout, mlp.wo)

    def forward(self, texts: list[str]) -> Tuple[torch.Tensor, torch.Tensor]:
        device = next(self.model.parameters()).device
        encoded = self.tokenizer(
            texts,
            truncation=True,
            max_length=self.max_length,
            padding=self.pad_mode,
            return_tensors="pt",
        )

        input_ids = encoded["input_ids"].to(device)
        attention_mask = encoded["attention_mask"].to(device)
        res = self.model(
            input_ids=input_ids,
            attention_mask=attention_mask,
            output_hidden_states=False,
        )["last_hidden_state"]

        return res, attention_mask.bool()
