import torch.nn as nn
from torch.nn import functional as F
from torch.nn import MultiheadAttention


class PackedAttention(nn.Module):
    """LoCoNet's batch-first FP8 projections for its fixed self/cross attention patterns."""
    def __init__(self, dim, heads, *, cross):
        super().__init__()
        self.heads = heads
        if cross:
            self.q = nn.Linear(dim, dim)
            self.kv = nn.Linear(dim, 2 * dim)
        else:
            self.qkv = nn.Linear(dim, 3 * dim)
        self.out_proj = nn.Linear(dim, dim)

    def forward(self, query, context):
        if hasattr(self, "qkv"):
            q, k, v = self.qkv(query).chunk(3, dim=-1)
        else:
            q = self.q(query)
            k, v = self.kv(context).chunk(2, dim=-1)
        batch, frames, dim = q.shape
        def heads(x):
            return x.reshape(batch, -1, self.heads, dim // self.heads).transpose(1, 2)
        output = F.scaled_dot_product_attention(heads(q), heads(k), heads(v))
        return self.out_proj(output.transpose(1, 2).reshape(batch, frames, dim))


class AttentionLayer(nn.Module):

    def __init__(self, d_model, nhead, dropout=0.1):
        super(AttentionLayer, self).__init__()
        self.self_attn = MultiheadAttention(d_model, nhead, dropout=dropout)

        self.linear1 = nn.Linear(d_model, d_model * 4)
        self.dropout = nn.Dropout(dropout)
        self.linear2 = nn.Linear(d_model * 4, d_model)

        self.norm1 = nn.LayerNorm(d_model)
        self.norm2 = nn.LayerNorm(d_model)
        self.dropout1 = nn.Dropout(dropout)
        self.dropout2 = nn.Dropout(dropout)

        self.activation = F.relu

    def forward(self, src, tar, adjust=False):
        if isinstance(self.self_attn, PackedAttention):
            src2 = self.self_attn(src, tar) if adjust else self.self_attn(tar, src)
        else:
            src = src.transpose(0, 1)
            tar = tar.transpose(0, 1)
            if adjust:
                src2 = self.self_attn(src, tar, tar, need_weights=False)[0]
            else:
                src2 = self.self_attn(tar, src, src, need_weights=False)[0]
        src = src + self.dropout1(src2)
        src = self.norm1(src)

        src2 = self.linear2(self.dropout(self.activation(self.linear1(src))))
        src = src + self.dropout2(src2)
        src = self.norm2(src)
        return src if isinstance(self.self_attn, PackedAttention) else src.transpose(0, 1)
