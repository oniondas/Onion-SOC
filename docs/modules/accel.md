# `mac_accel` — 4-lane fixed-point MAC / 1-D convolution accelerator

File: `rtl/accel/mac_accel.sv`. Golden model: `model/accel_model.py` (bit exact).
Registers: [memory_map.md §2.6](../spec/memory_map.md).

## 1. What it computes

Inputs are signed 16-bit (int16 or Q1.15), products 32-bit, accumulation 40-bit.

```
DOT : RESULT = sat32( (Σ_{i<LEN} X[i]·W[i] + r) >>> s )
FIR : Y[n]   = sat16( (Σ_{k<T}  W[k]·X[n+k] + r) >>> s ),    0 ≤ n < LEN,  LEN+T−1 ≤ 256
r = 2^(s−1) if s > 0 else 0         (round half up)
optional ReLU: y ← max(y, 0)  (after saturation)
```
FIR is the correlation form used by CNN layers (no kernel flip).
In Q1.15, a product of two Q1.15 numbers is Q2.30; `s = 15` returns it to Q1.15.

## 2. Why 40-bit accumulators (the overflow proof)

`|x·w| ≤ 32768·32768 = 2^30`. With at most 256 terms, `|Σ| ≤ 2^8·2^30 = 2^38`.
A signed accumulator needs 38 + 1 (sign) + 1 (the −2^38 edge) = **40 bits**, so intermediate
overflow is impossible; only the final value is rounded and saturated.
`model/accel_model.py:max_abs_sum()` checks this number.

## 3. Datapath and the banked buffers

![mac_accel datapath](../figures/accel.svg)

![mac_accel job FSM](../figures/fsm_accel.svg)
Why banking: FIR needs `X[n+k .. n+k+3]` for arbitrary *n*, i.e. 4 consecutive elements from an
**unaligned** start. Consecutive elements always fall into 4 different banks
(`e mod 4` are distinct), so one read per bank per cycle suffices. Bank *b* serves element

```
e_b = start + ((b − start) mod 4),   bank address = e_b >> 2,   lane = (b − start) mod 4
```
W is always read from aligned starts (`k` steps by 4), so lane *l* = bank *l*.

### v2.1: packed bus view (CTRL[4] PACK)
With PACK = 1, word i of the WBUF/XBUF/YBUF windows is the element pair `{e[2i+1], e[2i]}`
(i < 128), the layout of an `int16_t[]` in memory. Moving N samples then takes N/2 bus
beats instead of N, and a DMA copies them word for word.

Why it is free in the datapath: 2i is even, so elements 2i and 2i+1 sit in banks `2i mod 4`
and `2i mod 4 + 1`, which are always in the same row. A packed write is therefore two bank
writes in one cycle. Y was one 256 × 16 RAM; it is now an even bank and an odd bank of
128 × 16 each, so a packed read returns both halves at once. PACK changes only the bus
view; the engine is unchanged. This is tested in `test_accel.py::packed_view`, and the
system FIR goes from 26.6× to 32.5× with it (docs/v2/dma.md).

## 4. Throughput / latency

```
FIR busy cycles = LEN · ⌈T/4⌉ + 2        DOT busy cycles = ⌈LEN/4⌉ + 2
```
(+2 = pipeline fill: issue→read/multiply→accumulate.) Exposed in the `CYCLES` register and
checked against `accel_model.cycles()` in every test job.

## 5. Results (sw/demo, 16-tap moving-average FIR over 256 samples, Q1.15)

| implementation | cycles |
|---|---|
| software on the RV32IM core (-O2, uses MUL) | 56 432 (varies by ≈ 1 % with code layout in the I-cache) |
| accelerator engine only | 966 (**58×**) |
| accelerator incl. copying 256+16 inputs in and 241 outputs out over AXI-Lite | 7 189 (**7.8×**) |

The end-to-end number is dominated by uncached single-word bus copies (≈ 12–13 cycles per word):
that is exactly the motivation for the v2 DMA engine. (Before the critical-path fix in core.md §5
it was 6 680 cycles / 8.5×. The fix costs one extra cycle per uncached access: 513 words → +509
cycles. Cached code such as CoreMark is unaffected.)

## 6. Trade-offs

* 4 lanes: matches the 4-word bank structure and uses 4 DSP48s; 8 lanes would need 8 banks and
  double the accumulator adder tree for a block that is already bus-bound.
* No DMA in v1 (coherence-free; the CPU copies data). FIR LEN/T limited to 256 samples.
* Bus writes to buffers are ignored while `busy` (no read/write races).

## 7. Verification

`test_accel`: 40 random jobs (DOT/FIR, random LEN, T, shift ∈ {0,1,7,15,16,20,31}, ReLU), 20 % with
extreme ±32767/−32768 inputs to force saturation; every output compared bit-exactly with the
model, plus cycle counts, interrupt, W1C status and buffer read-back.
