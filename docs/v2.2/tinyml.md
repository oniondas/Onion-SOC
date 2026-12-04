# v2.2: tiny ML on OnionSoC (an int8 MNIST CNN)

## Why

The packed-SIMD unit ([simd.md](simd.md)) was built for the kernels a
microcontroller runs on sensor data, and quantised neural networks are the main
one. `sw/simdbench` measures single kernels: one dot product, one 64→16 dense
layer. This demo runs a whole network instead, start to finish, on the core:
an int8 convolutional network that reads handwritten digits (MNIST). It answers
the question a single-kernel benchmark cannot: once the convolutions, the
requantisation, the pooling and the bookkeeping are all included, how much does
SIMD buy on a real model, and how many inferences per second does the chip do?

Everything is written for this project: the training script, the quantiser, the
integer golden model and the C kernels. No inference runtime is used (no TFLite
Micro, no CMSIS-NN); the kernels follow the same ideas, written from the maths
below.

## Results (Arty A7-35T, 71.4 MHz, and Verilator: identical)

| | RV32IM | packed SIMD | speedup |
|---|---|---|---|
| cycles per inference (mean of 40 images) | 1,011,525 | 243,080 | **4.16×** |
| inferences per second at 71.4 MHz | 70.6 | **293.9** | |
| multiply-accumulates per cycle | 0.19 | 0.79 | |
| accuracy, first 40 MNIST test images | 40 / 40 | 40 / 40 | |
| accuracy, all 10,000 test images (host run of the same C) | 98.85 % | 98.85 % | |
| logits equal to the Python golden model | all | all | |

Per layer, mean cycles per image:

| layer | MACs | RV32IM | SIMD | speedup | what limits the SIMD version |
|---|---|---|---|---|---|
| conv1 3×3, 1→8 | 48,672 | 239,324 | 100,641 | 2.38× | requantisation: 9 MACs (3 instructions) per output, about 8 more to requantise and store it |
| maxpool 26→13 | – | 25,389 | 11,487 | 2.21× | loads; 3 `PMAXU.B` do 4 channels |
| conv2 3×3, 8→16 | 139,392 | 719,252 | 121,064 | **5.94×** | close to 1 `PM4ADDASU.B` + 1 load per cycle |
| maxpool 11→5 | – | 6,376 | 2,401 | 2.66× | as above |
| fc 400→10 | 4,000 | 20,992 | 7,346 | 2.86× | D-cache misses: the 4 KB of weights stream through a 4 KB direct-mapped cache |

The board log is
[fpga/vivado/results/v2.2/board_71mhz/tinyml_71m4.log](../../fpga/vivado/results/v2.2/board_71mhz/tinyml_71m4.log).
Its cycle counts match the Verilator model (FPGA build, `NOCG=1`) to within a
dozen cycles per inference, and the ASIC-style model (clock gates) gives the
same results.

Honest reading of the numbers:

* **4.2×, not the 6.3× of a long dot product.** conv2 gets 5.9×, close to the
  dot-product figure, because it is a long dot product (72 terms per output).
  conv1 has only 9 terms per output (one input channel), so the fixed cost of
  requantising each output dominates, and SIMD does nothing for that part. Amdahl
  takes the rest: the layers SIMD helps least are half of the SIMD run time.
* **0.79 MACs per cycle against a peak of 4.** The peak needs one `PM4ADDASU.B`
  per cycle with both operands already in registers. Every weight has to be
  loaded (1 instruction per 4 MACs), and each output needs a requantisation.
* **The scalar baseline is written to be fair**, not to flatter the speedup:
  conv1 loads the 9 pixels once and reuses them for all 8 channels, the inner
  loops are unrolled, and it uses the same per-layer requantisation. An earlier,
  naive scalar version was 1.78 M cycles; the 1.01 M here is the one compared.

## The network

    28×28×1 ─conv 3×3, 8, ReLU─▶ 26×26×8 ─maxpool 2─▶ 13×13×8
            ─conv 3×3, 16, ReLU─▶ 11×11×16 ─maxpool 2─▶ 5×5×16 ─FC─▶ 10 logits

5,258 parameters, 192,064 multiply-accumulates per image. Valid (unpadded)
convolutions, so the kernels have no border cases. A second pooling of 11×11
floors to 5×5, dropping the last row and column, as `max_pool2d` does.

**Why this model.** OnionSoC has 64 KB of SRAM for code, data, stack and the
test images together. A convolutional network is the case that matters: it is
what keyword spotting and small vision models are built from, and it exercises
the hard part (channels-last data layout, filter reuse) that a dense layer does
not. This one fits with room to spare:

| | bytes |
|---|---|
| model: int8 weights + per-channel {bias, M0} + FC biases | 5,480 |
| activation buffers (input, conv1, pool1, conv2, pool2) | 9,884 |
| kernels (`nn.o` code), both versions | about 5,200 |
| 40 test images + labels + golden logits | 33,000 |
| whole firmware image, including the test data | 60,584 of 65,536 |

Without the test data, the model, its buffers, the kernels and the console code
(printf, start-up) take about 27 KB.

**Training** (`model/tinyml/train.py`, PyTorch on a CPU, about a minute): Adam
with a one-cycle learning rate, 12 epochs, random ±2 pixel shifts. Float test
accuracy 98.83 %. The input is the raw pixel divided by 255, exactly the uint8
value the chip will read.

## Quantisation

`model/tinyml/quant.py` turns the float network into integers and is the golden
model: every number the chip computes is defined there first, with Python
integers.

**Values.** A real value is a scale times an integer: a = s·q, with no zero
point (symmetric). Every activation is the input image or the output of a ReLU,
so it is never negative and is stored as **uint8** (0…255): one bit more
resolution than int8 for free. Weights are **int8** (−127…127). The product of
the two is exactly what `PM4ADDASU.B` computes (rs1 signed, rs2 unsigned), four
at a time.

**Weights.** Each output channel c of a convolution gets its own scale,
s_w[c] = max|w_c| / 127. One small filter would otherwise waste most of the
range of a large one. The last layer uses one scale for the whole matrix: its
int32 sums are the logits, and argmax compares them with each other, which is
only valid if they share one scale. (The first version used per-channel scales
there too and lost 0.5 % accuracy; this is the bug that cost.)

**One layer** with input scale s_in and output scale s_out:

    acc   = b_q + Σ w_q · x_q                    exact in int32: |acc| < 72·127·255 + |b_q| < 2^22
    real  = s_in · s_w[c] · acc
    q_out = clamp(round(acc · M[c]), 0, 255),    M[c] = s_in · s_w[c] / s_out

with the bias stored in the same scale as the sum, b_q = round(b / (s_in·s_w[c])).
The clamp at 0 is the ReLU. s_out is the largest activation seen over 5,000
training images, divided by 255, measured on the integer network itself so that
calibration sees the rounding the chip will see.

**The multiplier.** M is a real number below 1. It becomes an integer M0 < 2^31
per channel and one right shift r per layer, M ≈ M0 / 2^r, and

    q_out = (acc · M0 + 2^(r−1)) >> r            (round half up)

One shift per layer, not per channel, so the kernel keeps it as an immediate:
r is the largest value for which every channel's M0 still fits below 2^31.
The largest M0 is then in [2^30, 2^31) and the smaller ones keep at least 29
significant bits. Here r = 39 in both layers.

**Only the high word.** acc · M0 is a 64-bit product, but the kernel never needs
its low word. Write acc · M0 = hi · 2^32 + lo with 0 ≤ lo < 2^32 and r = 32 + k,
k ≥ 1. The rounding term 2^(r−1) = 2^(k−1) · 2^32 is a whole multiple of 2^32, so

    (acc·M0 + 2^(r−1)) >> r = ⌊(hi·2^32 + lo + 2^(k−1)·2^32) / 2^(32+k)⌋
                            = ⌊(hi + 2^(k−1) + lo/2^32) / 2^k⌋
                            = (hi + 2^(k−1)) >> k

because hi + 2^(k−1) is an integer and lo/2^32 < 1 cannot carry it past the
next multiple of 2^k. So requantisation is one `MULH`, one add, one shift and a
clamp (`MIN`/`MAX` from Zbb), and it is still exactly the 64-bit formula the
Python model uses. `quant.py` asserts k ≥ 1.

**Max-pooling** takes the largest of four uint8 values. Requantisation is
monotonic, so pooling after it gives the same result as pooling before it.

**Accuracy.** Float 98.83 %, int8 **98.85 %** on the 10,000 test images (two
more right than the float network: rounding noise, not an improvement).

## Kernels (`sw/tinyml/nn.c`)

All activations are **channels-last (HWC)**: the 8 or 16 channels of one pixel
are adjacent bytes, so one 32-bit word holds 4 channels. The weights are stored
in the matching order, [out][ky][kx][in].

**conv2 (8→16).** Under one kernel row, three input pixels × 8 channels are 24
contiguous bytes: 6 words. The whole 3×3×8 input patch is 18 words, loaded into
registers once per output pixel and reused by all 16 output channels. Per output
channel that leaves 18 weight loads and 18 `PM4ADDASU.B`, split over two
accumulators. RV32IM needs 72 × (load weight, load pixel, `MUL`, `ADD`).

**conv1 (1→8).** One input channel means a kernel row is 3 pixels, not a
multiple of 4. The weights are padded to 4 per row with a zero, and the
4-pixel window starting at column x is built from the two aligned words around
it with a funnel shift ((w0 >> 8s) | (w1 << (32 − 8s)), s = x mod 4). The window
is built once per output pixel and reused by the 8 output channels, which are
unrolled: 3 `PM4ADDASU.B` per output instead of 9 multiply-adds. The 4th byte of
the window meets the zero weight, so whatever it holds does not matter. The
input buffer has 4 spare bytes because the window at the last column reads one
word past the image.

**Max-pool.** `PMAXU.B` is a max over 4 channels; three of them reduce a 2×2
block of 4 channels.

**fc (400→10).** 100 words per output, four accumulators.

**Scheduling by hand.** GCC sees each `.insn` as an opaque asm statement and
puts every weight load directly in front of the `PM4ADDASU.B` that uses it. On
a 5-stage pipeline that is a load-use bubble on every SIMD instruction. In the
two convolutions the loads and the dot products are both written as `asm
volatile`, which GCC never reorders against each other, so the C source decides
the order: each weight is loaded two instructions before its use. This took
conv2 from 4.6× to 5.8×.

## Verification

Three levels, each against the same golden numbers:

1. **Host, all 10,000 images.** `make -C sw/tinyml host` compiles `nn.c` for the
   host, with `simd_host.h` standing in for the two instructions (written from
   the draft's semantics, like `model/psimd.py`). Both paths must reproduce all
   100,000 golden logits exactly. This finds indexing and layout bugs on the
   whole test set.
2. **RTL simulation.** `sw/tinyml` on the Verilator model of the SoC runs both
   paths on 40 images with the real `PM4ADDASU.B` / `PMAXU.B` hardware and checks
   every logit against `golden_logits` from `quant.py`. `scripts/run_system_tests.py`
   runs a 4-image version on every regression, on both the ASIC-style and the
   FPGA-style model.
3. **The board.** The same firmware (only the UART divider differs) on the Arty
   at 71.4 MHz: 40/40, bit-exact, `TINYML PASSED`.

The 40 images are the first 40 of the MNIST test set, not chosen. The network
gets all of them right; on the full set it is wrong on 115 of 10,000.

## Reproduce

```sh
python3 model/tinyml/train.py         # optional: weights_float.npz is in the repo
python3 model/tinyml/quant.py         # int8 model, golden logits, sw/tinyml/*.h
make -C sw/tinyml host                # C kernels vs golden, 10,000 images
make -C sw/tinyml && make -C tb/verilator NOCG=1
tb/verilator/obj_dir_nocg/Vsoc_top +sram=sw/tinyml/build/tinyml.hex +uart_div=4 +max_cycles=200000000
make -C sw/tinyml UART_DIV=867        # board image (build/tinyml.bin), 71.4 MHz Arty
```

`train.py` needs PyTorch; `quant.py` needs only NumPy. Both fetch MNIST into
`model/tinyml/data/` (not committed). The generated headers are committed, so
the firmware builds without either.
