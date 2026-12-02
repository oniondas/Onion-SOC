"""Bit-exact golden model of rtl/accel/mac_accel.sv.

    DOT : RESULT = sat32( (Σ_{i<LEN} X[i]·W[i] + r) >> s )
    FIR : Y[n]   = sat16( (Σ_{k<T}  W[k]·X[n+k] + r) >> s ),  n < LEN
    r = 2^(s−1) if s > 0 else 0  ;  ">>" is arithmetic (floor) shift
    optional ReLU after saturation.

Python ints are unbounded, so the model computes the exact sum; the RTL's
40-bit accumulator is proven sufficient by `max_abs_sum()` below.
"""


def s16(v):
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def sat(v, bits):
    hi, lo = (1 << (bits - 1)) - 1, -(1 << (bits - 1))
    return max(lo, min(hi, v))


def round_shift(acc, s):
    r = (1 << (s - 1)) if s > 0 else 0
    return (acc + r) >> s          # Python >> on negatives = floor = arithmetic shift


def dot(x, w, n, s, relu=False):
    acc = sum(s16(x[i]) * s16(w[i]) for i in range(n))
    y = sat(round_shift(acc, s), 32)
    return max(y, 0) if relu else y


def fir(x, w, n_out, taps, s, relu=False):
    out = []
    for n in range(n_out):
        acc = sum(s16(w[k]) * s16(x[n + k]) for k in range(taps))
        y = sat(round_shift(acc, s), 16)
        out.append(max(y, 0) if relu else y)
    return out


def cycles(mode_fir, n, taps):
    """Engine busy cycles predicted from the 4-lane, 6-stage pipeline (v2.2)."""
    steps = n * -(-taps // 4) if mode_fir else -(-n // 4)
    return steps + 5          # issue -> read/mul -> reduce -> acc -> shift -> write: 5 cycles of fill


def max_abs_sum(terms=256):
    """Worst-case |Σ| = terms · 32768² → bits needed for a signed accumulator."""
    m = terms * 32768 * 32768
    return m, m.bit_length() + 1
