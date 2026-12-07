"""Single-token FP8 projections on Ada. Larger batches use a tensor-core GEMM."""

import triton
import triton.language as tl


@triton.jit
def _gemv(x, weight, scales, bias, out, n: tl.constexpr, k: tl.constexpr,
          rows: tl.constexpr, width: tl.constexpr, has_bias: tl.constexpr):
    row = tl.program_id(0) * rows + tl.arange(0, rows)
    col = tl.arange(0, width)
    vector = tl.load(x + col, col < k, 0).to(tl.float32)
    activation_scale = tl.maximum(tl.max(tl.abs(vector), axis=0), 1e-10) / 448.0
    vector = tl.maximum(-448.0, tl.minimum(vector / activation_scale, 448.0)).to(tl.float8e4nv).to(tl.float32)
    # Reading bytes allows the final partial tile to use a masked zero on SM89.
    packed = tl.load(weight.to(tl.pointer_type(tl.uint8)) + row[:, None] * k + col[None, :],
                     (row[:, None] < n) & (col[None, :] < k), 0)
    values = packed.to(tl.float8e4nv, bitcast=True).to(tl.float32)
    result = tl.sum(values * vector[None, :], axis=1) * tl.load(scales + row, row < n, 0) * activation_scale
    if has_bias:
        result += tl.load(bias + row, row < n, 0)
    tl.store(out + row, result, row < n)


def decode_gemv(x, weight, scales, bias):
    n, k = weight.shape
    out = x.new_empty((1, n))
    _gemv[(triton.cdiv(n, 4),)](x, weight, scales, bias if bias is not None else x, out,
                                 n, k, 4, triton.next_power_of_2(k), bias is not None, num_warps=4)
    return out
