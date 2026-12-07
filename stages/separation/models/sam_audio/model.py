# Copyright (c) Meta Platforms, Inc. and affiliates. All Rights Reserved

import math
import re
from dataclasses import dataclass
from typing import Any, Dict, Optional

import torch
from torchdiffeq import odeint

from .align import AlignModalities
from .codec import DACVAE
from .config import SAMAudioConfig
from .text_encoder import T5TextEncoder
from .transformer import DiT
from .processor import Batch

DFLT_ODE_OPT = {"method": "midpoint", "options": {"step_size": 2 / 32}}


class SinusoidalEmbedding(torch.nn.Module):
    def __init__(self, dim, theta=10000):
        super().__init__()
        assert (dim % 2) == 0
        half_dim = dim // 2
        inv_freq = torch.exp(
            -math.log(theta) * torch.arange(half_dim).float() / half_dim
        )
        self.register_buffer("inv_freq", inv_freq, persistent=False)

    def forward(self, x, pos=None):
        if pos is None:
            seq_len, device = x.shape[1], x.device
            pos = torch.arange(seq_len, device=device)

        emb = torch.einsum("i, j -> i j", pos, self.inv_freq)
        emb = torch.cat((emb.cos(), emb.sin()), dim=-1)
        return emb


class EmbedAnchors(torch.nn.Module):
    def __init__(self, num_embeddings: int, embedding_dim: int, out_dim: int):
        super().__init__()
        self.embed = torch.nn.Embedding(
            num_embeddings + 1, embedding_dim, padding_idx=num_embeddings
        )
        self.gate = torch.nn.Parameter(torch.tensor([0.0]))
        self.proj = torch.nn.Linear(embedding_dim, out_dim, bias=False)

    def forward(
        self,
        x: torch.Tensor,
        anchor_ids: Optional[torch.Tensor] = None,
        anchor_alignment: Optional[torch.Tensor] = None,
    ):
        if anchor_ids is None:
            return x

        embs = self.embed(anchor_ids.gather(1, anchor_alignment))
        proj = self.proj(embs)
        return x + self.gate.tanh() * proj


@dataclass
class SeparationResult:
    target: list[torch.Tensor]
    residual: list[torch.Tensor]
    noise: torch.Tensor


class SAMAudio(torch.nn.Module):
    config_cls = SAMAudioConfig
    revision = None

    def __init__(self, cfg: SAMAudioConfig, *, include_vision=True, load_text_weights=True):
        super().__init__()
        self.audio_codec = DACVAE(cfg.audio_codec)
        self.text_encoder = T5TextEncoder(cfg.text_encoder, load_weights=load_text_weights)
        self.vision_dim = cfg.vision_encoder.dim
        self.vision_encoder = None
        if include_vision:
            from .vision_encoder import PerceptionEncoder
            self.vision_encoder = PerceptionEncoder(cfg.vision_encoder)
        self.transformer = DiT(cfg.transformer)
        self.proj = torch.nn.Linear(cfg.in_channels, cfg.transformer.dim)
        self.align_masked_video = AlignModalities(
            cfg.vision_encoder.dim, cfg.transformer.dim
        )
        self.embed_anchors = EmbedAnchors(
            cfg.num_anchors, cfg.anchor_embedding_dim, cfg.transformer.dim
        )
        self.memory_proj = torch.nn.Linear(cfg.text_encoder.dim, cfg.transformer.dim)
        self.timestep_emb = SinusoidalEmbedding(cfg.transformer.dim)

    @property
    def sample_rate(self):
        return self.audio_codec.sample_rate

    def align_inputs(
        self,
        noisy_audio,
        audio_features: torch.Tensor,
        masked_video_features: Optional[torch.Tensor] = None,
        anchor_ids: Optional[torch.Tensor] = None,
        anchor_alignment: Optional[torch.Tensor] = None,
    ):
        x = torch.cat(
            [
                noisy_audio,
                torch.zeros_like(audio_features),
                audio_features,
            ],
            dim=2,
        )

        projected = self.proj(x)
        aligned = self.align_masked_video(projected, masked_video_features)
        aligned = self.embed_anchors(aligned, anchor_ids, anchor_alignment)
        return aligned

    def forward(
        self,
        noisy_audio: torch.Tensor,
        audio_features: torch.Tensor,
        text_features: torch.Tensor,
        time: torch.Tensor,
        masked_video_features: Optional[torch.Tensor] = None,
        text_mask: Optional[torch.Tensor] = None,
        anchor_ids: Optional[torch.Tensor] = None,
        anchor_alignment: Optional[torch.Tensor] = None,
        audio_pad_mask: Optional[torch.Tensor] = None,
    ):
        """
        Forward pass for the model.  Represents one function evaluation of the ODE.
        In the below descriptions, B is batch size, T is sequence length, C is channel size.
        Note that the size of C and T may vary across arguments (ex. text_features vs. audio_features),
        it is used only to designate a Channel or time/sequence-length dimension respectively.

        Args:
            noisy_audio (torch.Tensor): Noisy audio input tensor (being denoised).
            audio_features (torch.Tensor): Clean audio features [B x T x C].
            text_features (torch.Tensor): Encoded text features tensor [B x T x C].
            time (torch.Tensor): Timestep tensor for positional encoding [B].
            masked_video_features (Optional[torch.Tensor], optional): Masked video features tensor. [B x C x T].
            text_mask (Optional[torch.Tensor], optional): Padding mask for text features. [B x T].
            anchor_ids (Optional[torch.Tensor], optional): Anchor IDs tensor. Defaults to None [B x T].
            anchor_alignment (Optional[torch.Tensor], optional): Anchor alignment tensor. B x T.
            audio_pad_mask (Optional[torch.Tensor], optional): Padding mask for audio input. [B x T].

        Returns:
            torch.Tensor
        """
        aligned_inputs = self.align_inputs(
            noisy_audio,
            audio_features,
            masked_video_features=masked_video_features,
            anchor_ids=anchor_ids,
            anchor_alignment=anchor_alignment,
        )

        memory = timestep_emb = self.timestep_emb(time, pos=time).unsqueeze(1)
        if text_features is not None:
            memory = self.memory_proj(text_features) + timestep_emb

        dtype = self.transformer.final_layer_scale_shift_table.dtype
        return self.transformer(
            aligned_inputs.to(dtype),
            time.to(dtype),
            padding_mask=audio_pad_mask,
            memory=memory.to(dtype),
            memory_padding_mask=text_mask,
        ).to(noisy_audio.dtype)

    def _get_audio_features(self, audios: torch.Tensor):
        audio_features = self.audio_codec(audios).transpose(1, 2)
        return torch.cat([audio_features, audio_features], dim=2)

    def _get_video_features(self, video, audio_features):
        B, T, _ = audio_features.shape
        if video is None:
            return audio_features.new_zeros(B, self.vision_dim, T)
        else:
            if self.vision_encoder is None:
                raise ValueError("Masked video requires the SAM vision encoder")
            return self.vision_encoder(video).transpose(1, 2)

    def _get_forward_args(self, batch: Batch):
        audio_features = self._get_audio_features(batch.audios)
        text_features, text_mask = self.text_encoder(batch.descriptions)
        audio_mask = batch.audio_pad_mask
        if hasattr(self.transformer.layers[0].attention, "qkv"):
            # Check once per clip. Real padding must still be masked in every ODE step.
            if audio_mask is not None and bool(audio_mask.all()):
                audio_mask = None
            if text_mask is not None and bool(text_mask.all()):
                text_mask = None
        return {
            "audio_features": audio_features,
            "text_features": text_features,
            "text_mask": text_mask,
            "masked_video_features": self._get_video_features(batch.masked_video, audio_features),
            "anchor_ids": batch.anchor_ids,
            "anchor_alignment": batch.anchor_alignment,
            "audio_pad_mask": audio_mask,
        }

    @torch.inference_mode()
    def separate(self, batch: Batch, noise: Optional[torch.Tensor] = None,
                 ode_opt: Dict[str, Any] = DFLT_ODE_OPT, *, seeds=None) -> SeparationResult:
        forward_args = self._get_forward_args(batch)
        audio_features = forward_args["audio_features"]
        batch_size, frames, channels = audio_features.shape
        channels //= 2
        watermark_generators = None
        if seeds is not None:
            if len(seeds) != batch_size or noise is not None:
                raise ValueError("Supply either noise or one seed per SAM input")
            noise = torch.empty_like(audio_features)
            watermark_generators = [torch.Generator(device="cpu").manual_seed(seed) for seed in seeds]
            for row, seed, cpu_rng in zip(noise, seeds, watermark_generators, strict=True):
                generator = cpu_rng if row.device.type == "cpu" else torch.Generator(device=row.device).manual_seed(seed)
                row.normal_(generator=generator)
        elif noise is None:
            noise = torch.randn_like(audio_features)

        def vector_field(time, noisy_audio):
            return self.forward(noisy_audio=noisy_audio,
                                time=time.expand(noisy_audio.size(0)), **forward_args)

        states = odeint(vector_field, noise, torch.tensor([0.0, 1.0], device=noise.device), **ode_opt)
        generated_features = states[-1].transpose(1, 2)
        wavs = self.audio_codec.decode(generated_features.reshape(2 * batch_size, channels, frames),
                                       watermark_generators=watermark_generators).view(
            batch_size, 2, -1)
        sizes = self.audio_codec.feature_idx_to_wav_idx(batch.sizes)
        target = self.unbatch(wavs[:, 0].view(batch_size, 1, -1), sizes)
        residual = self.unbatch(wavs[:, 1].view(batch_size, 1, -1), sizes)
        return SeparationResult(target=[wav[0] for wav in target],
                                residual=[wav[0] for wav in residual], noise=noise)

    def unbatch(self, wavs: torch.Tensor, sizes: torch.Tensor, time_dim: int = -1):
        result = []
        for row, size in zip(wavs, sizes, strict=False):
            result.append(row.narrow(dim=time_dim, start=0, length=size))
        return result

    def load_state_dict(self, state_dict, strict=True):
        if strict:
            missing_keys, unexpected_keys = super().load_state_dict(
                state_dict, strict=False
            )
            # We load this directly from HF, not in checkpoint
            skip_regex = re.compile(
                "(^text_encoder|^visual_ranker|^text_ranker|^span_predictor)"
            )
            missing_keys = [x for x in missing_keys if not re.search(skip_regex, x)]
            if len(missing_keys) > 0 or len(unexpected_keys) > 0:
                raise RuntimeError(
                    f"Missing keys: {missing_keys}, unexpected_keys: {unexpected_keys}"
                )


__all__ = ["SAMAudio"]
