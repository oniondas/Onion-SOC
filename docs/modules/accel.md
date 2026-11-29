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

```
          ┌──bank0─┐┌──bank1─┐┌──bank2─┐┌──bank3─┐    X buffer (elements e ≡ b mod 4 in bank b)
 P0 issue │ 64×16  ││ 64×16  ││ 64×16  ││ 64×16  │    same for W
          └───┬────┘└───┬────┘└───┬────┘└───┬────┘
 P1 read      └── rotate by (start mod 4) ──┘   → 4 lanes:  p_l = x_l · w_l   (DSP48)
 P2 acc                 acc += p0 + p1 + p2 + p3 ;  last step → round, saturate, ReLU, write Y
```
Why banking: FIR needs `X[n+k .. n+k+3]` for arbitrary *n*, i.e. 4 consecutive elements from an
**unaligned** start. Consecutive elements always fall into 4 different banks
(`e mod 4` are distinct), so one read per bank per cycle suffices. Bank *b* serves element

```
e_b = start + ((b − start) mod 4),   bank address = e_b >> 2,   lane = (b − start) mod 4
```
W is always read from aligned starts (`k` steps by 4), so lane *l* = bank *l*.

## 4. Throughput / latency

```
FIR busy cycles = LEN · ⌈T/4⌉ + 2        DOT busy cycles = ⌈LEN/4⌉ + 2
```
(+2 = pipeline fill: issue→read/multiply→accumulate.) Exposed in the `CYCLES` register and
checked against `accel_model.cycles()` in every test job.

## 5. Results (sw/demo, 16-tap moving-average FIR over 256 samples, Q1.15)

| implementation | cycles |
|---|---|
| software on the RV32IM core (-O2, uses MUL) | 56 895 |
| accelerator engine only | 966 (**58×**) |
| accelerator incl. copying 256+16 inputs in and 241 outputs out over AXI-Lite | 7 189 (**7.9×**) |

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
