"""
Integer golden model of the tiny-ML MNIST CNN, and the exporter for the firmware.

    python3 model/tinyml/quant.py [--images N]

Reads weights_float.npz (from train.py), quantises it, runs the integer network on
all 10,000 MNIST test images, and writes

    sw/tinyml/model_weights.h  int8 weights, int32 biases, requantisation constants
    sw/tinyml/test_vectors.h   the first N test images, labels and golden logits
    model/tinyml/golden_logits.bin   int32 logits of all 10,000 test images
                                     (checked against the C kernels on the host)

Every number the chip computes is defined here first, with Python integers, so
the firmware has one thing to match bit for bit.

Quantisation (symmetric weights, zero point 0 everywhere, the TFLite int8 scheme
without the zero-point terms):

  * activation a (real) = s_a * q_a. Every activation is either the input or the
    output of a ReLU, so it is never negative and is kept as uint8 (0..255): one
    bit more resolution than int8 for free. The input is the raw pixel, s = 1/255.
  * weight of output channel c: s_w[c] = max|w_c| / 127, q_w = round(w / s_w[c]),
    int8 in -127..127. The convolutions use one scale per output channel (one
    small filter should not waste the range of another). The last layer uses one
    scale for the whole tensor, because its raw int32 sums are compared with each
    other by argmax, and that is only valid if they share a scale.
  * bias: q_b = round(b / (s_in * s_w[c])), int32, the same scale as the sum.
  * layer:  acc = q_b + sum q_w * q_in               (exact in int32)
            q_out = clamp(round(acc * M[c]), 0, 255),  M[c] = s_in s_w[c] / s_out
    M is a real number < 1. It is stored as an integer M0 < 2^31 per channel and
    one shift r per layer, M ~= M0 / 2^r, and applied as
            q_out = (acc * M0 + 2^(r-1)) >> r          (round half up)
  * s_out of each layer = (largest activation over 5,000 training images) / 255,
    measured on the integer network itself, so calibration sees the rounding the
    chip will see. Max-pooling picks the largest of four values; requant is
    monotonic, so pooling after requant equals pooling before it.
  * the last layer has no requant: its int32 sums are the logits, argmax decides
    (the first index wins a tie, in C and here).

Products are int8 weight x uint8 activation, which is what PM4ADDASU.B computes
(rs1 signed, rs2 unsigned), four per instruction.
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mnist  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))


# ---------------------------------------------------------------- quantisation
def quant_weights(w, per_channel=True):
    """Symmetric int8, one scale per output channel (or one for the tensor). w: [C, ...]."""
    amax = np.abs(w.reshape(w.shape[0], -1)).max(axis=1)
    if not per_channel:
        amax = np.full_like(amax, amax.max())
    s = amax / 127.0
    q = np.round(w / s.reshape((-1,) + (1,) * (w.ndim - 1))).astype(np.int64)
    assert q.min() >= -127 and q.max() <= 127
    return q, s


def quant_mult(ms):
    """Real multipliers 0 < m < 1 of one layer -> [(M0, r)], m ~= M0 / 2^r.

    One shift r for the whole layer (so the firmware keeps it in a register),
    the largest r for which every M0 = round(m * 2^r) still fits below 2^31.
    The largest multiplier then has M0 in [2^30, 2^31) and the others lose at
    most a bit or two of their 31: irrelevant next to 8-bit activations.
    """
    mmax = max(ms)
    r = 0
    while round(mmax * (1 << (r + 1))) < (1 << 31):
        r += 1
    # The firmware computes the rounding shift from the high word of acc*M0 only,
    # which is exact when r >= 33 (see docs/v2.2/tinyml.md). Check it holds.
    assert 33 <= r <= 62, r
    return [(int(round(m * (1 << r))), r) for m in ms]


def requant(acc, m0, r, relu=True):
    """acc int64 array [..., C]; m0, r per channel. Round half up, clamp to int8."""
    out = (acc * m0 + (np.int64(1) << (r - 1))) >> r
    return np.clip(out, 0, 255) if relu else out


# ---------------------------------------------------------------- integer layers (HWC)
def conv3x3(x, w, b):
    """x [N, H, W, Cin] int, w [Cout, 3, 3, Cin] int, b [Cout] -> int64 [N, H-2, W-2, Cout]."""
    n, h, wd, ci = x.shape
    cols = np.stack([x[:, ky:ky + h - 2, kx:kx + wd - 2, :]
                     for ky in range(3) for kx in range(3)], axis=3)     # N,Ho,Wo,9,Cin
    cols = cols.reshape(n, h - 2, wd - 2, 9 * ci).astype(np.int64)
    return cols @ w.reshape(w.shape[0], -1).T.astype(np.int64) + b


def maxpool2(x):
    n, h, w, c = x.shape
    h2, w2 = h // 2, w // 2
    x = x[:, :2 * h2, :2 * w2, :].reshape(n, h2, 2, w2, 2, c)
    return x.max(axis=(2, 4))


class QNet:
    def __init__(self, fw, calib):
        # torch layouts: conv [Cout, Cin, kh, kw] -> HWC order [Cout, kh, kw, Cin]
        w1 = fw["conv1.weight"].transpose(0, 2, 3, 1)
        w2 = fw["conv2.weight"].transpose(0, 2, 3, 1)
        wf = fw["fc.weight"]
        s_in = 1.0 / 255
        self.w1, sw1 = quant_weights(w1)
        self.b1 = np.round(fw["conv1.bias"] / (s_in * sw1)).astype(np.int64)
        a1 = conv3x3(calib, self.w1, self.b1)
        # s_out from real-valued activation max: real = acc * s_in * s_w[c]
        s1 = (np.maximum(a1, 0) * (s_in * sw1)).max() / 255.0
        self.m1 = quant_mult([s_in * s / s1 for s in sw1])
        p1 = maxpool2(self._rq(a1, self.m1))

        self.w2, sw2 = quant_weights(w2)
        self.b2 = np.round(fw["conv2.bias"] / (s1 * sw2)).astype(np.int64)
        a2 = conv3x3(p1, self.w2, self.b2)
        s2 = (np.maximum(a2, 0) * (s1 * sw2)).max() / 255.0
        self.m2 = quant_mult([s1 * s / s2 for s in sw2])

        self.wf, swf = quant_weights(wf, per_channel=False)
        self.bf = np.round(fw["fc.bias"] / (s2 * swf)).astype(np.int64)
        self.scales = dict(s_in=s_in, s1=s1, s2=s2, s_logit=s2 * swf)

    @staticmethod
    def _rq(acc, m):
        m0 = np.array([a for a, _ in m], np.int64)
        r = np.array([b for _, b in m], np.int64)
        return requant(acc, m0, r)

    def forward(self, x):
        """x: [N, 28, 28] int (raw pixels). Returns int64 logits [N, 10]."""
        x = x[..., None].astype(np.int64)
        p1 = maxpool2(self._rq(conv3x3(x, self.w1, self.b1), self.m1))
        p2 = maxpool2(self._rq(conv3x3(p1, self.w2, self.b2), self.m2))
        flat = p2.reshape(p2.shape[0], -1)                  # HWC flatten, as in train.py
        return flat @ self.wf.T + self.bf


def float_forward(fw, x):
    """Reference float network in numpy (same maths as train.Net)."""
    x = x[..., None].astype(np.float64) / 255.0

    def conv(x, w, b):
        n, h, wd, ci = x.shape
        cols = np.stack([x[:, ky:ky + h - 2, kx:kx + wd - 2, :]
                         for ky in range(3) for kx in range(3)], axis=3).reshape(n, h - 2, wd - 2, -1)
        return cols @ w.transpose(0, 2, 3, 1).reshape(w.shape[0], -1).T + b
    a = maxpool2(np.maximum(conv(x, fw["conv1.weight"], fw["conv1.bias"]), 0))
    a = maxpool2(np.maximum(conv(a, fw["conv2.weight"], fw["conv2.bias"]), 0))
    return a.reshape(a.shape[0], -1) @ fw["fc.weight"].T + fw["fc.bias"]


# ---------------------------------------------------------------- export
def c_array(ctype, name, vals, per_line=16, align=4):
    vals = [int(v) for v in np.asarray(vals).ravel()]
    lines = [", ".join(str(v) for v in vals[i:i + per_line]) for i in range(0, len(vals), per_line)]
    body = ",\n    ".join(lines)
    return f"static const {ctype} {name}[{len(vals)}] __attribute__((aligned({align}))) = {{\n    {body}\n}};\n"


def export(q, test_x, test_y, logits, n_img, outdir):
    # conv1 kernel rows padded to 4 taps (4th = 0): one 32-bit word per row,
    # so the SIMD kernel does a row with one PM4ADDASU.B. The scalar kernel reads
    # the same array and skips the pad.
    w1 = np.zeros((8, 3, 4), np.int64)
    w1[:, :, :3] = q.w1[..., 0]
    m1 = np.array(q.m1)
    m2 = np.array(q.m2)
    head = ["// {} -- generated by model/tinyml/quant.py, do not edit.",
            "// {}", "#ifndef {}", "#define {}", "#include <stdint.h>", ""]

    def write(name, what, guard, body):
        h = [line.format(x) for line, x in zip(head, [name, what, guard, guard, "", ""])]
        with open(os.path.join(outdir, name), "w") as f:
            f.write("\n".join(h + body + ["#endif"]) + "\n")

    write("model_weights.h", "Quantised MNIST CNN: int8 weights (HWC order); {bias, M0} per output "
          "channel, shift K = r - 32 per layer (docs/v2.2/tinyml.md).", "MODEL_WEIGHTS_H", [
        c_array("int8_t", "conv1_w", w1),                  # [8][3][4]
        f"#define CONV1_K {m1[0, 1] - 32}        // requant: q = (MULH(acc, M0) + 2^(K-1)) >> K",
        c_array("int32_t", "conv1_q", np.stack([q.b1, m1[:, 0]], 1), per_line=8),
        c_array("int8_t", "conv2_w", q.w2),                # [16][3][3][8]
        f"#define CONV2_K {m2[0, 1] - 32}",
        c_array("int32_t", "conv2_q", np.stack([q.b2, m2[:, 0]], 1), per_line=8),
        c_array("int8_t", "fc_w", q.wf),                   # [10][400], HWC flatten
        c_array("int32_t", "fc_b", q.bf)])
    write("test_vectors.h", "The first N_IMAGES MNIST test images (raw pixels), labels, and the "
          "golden int32 logits of the integer model.", "TEST_VECTORS_H", [
        f"#define N_IMAGES {n_img}", "",
        c_array("uint8_t", "test_images", test_x[:n_img], per_line=28),
        c_array("uint8_t", "test_labels", test_y[:n_img]),
        c_array("int32_t", "golden_logits", logits[:n_img], per_line=10)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", type=int, default=40)
    args = ap.parse_args()
    fw = dict(np.load(os.path.join(HERE, "weights_float.npz")))
    tx, ty, vx, vy = mnist.load()
    calib = tx[:5000][..., None].astype(np.int64)
    q = QNet(fw, calib)
    x = vx.astype(np.int64)
    logits = np.concatenate([q.forward(x[i:i + 1000]) for i in range(0, len(x), 1000)])
    assert np.abs(logits).max() < 2 ** 31
    acc_int = (logits.argmax(1) == vy).mean()
    acc_flt = (float_forward(fw, x).argmax(1) == vy).mean()
    print(f"float accuracy (numpy) {acc_flt * 100:.2f}%   int8 accuracy {acc_int * 100:.2f}%  "
          f"(10,000 MNIST test images)")
    print(f"first {args.images} images: {int((logits[:args.images].argmax(1) == vy[:args.images]).sum())} correct")
    print("scales:", {k: (float(v) if np.ndim(v) == 0 else "per-channel") for k, v in q.scales.items()})
    print("conv1 shifts r:", [r for _, r in q.m1], " conv2 shifts r:", [r for _, r in q.m2])
    logits.astype("<i4").tofile(os.path.join(HERE, "golden_logits.bin"))
    os.makedirs(os.path.join(ROOT, "sw/tinyml"), exist_ok=True)
    export(q, vx, vy, logits, args.images, os.path.join(ROOT, "sw/tinyml"))


if __name__ == "__main__":
    main()
