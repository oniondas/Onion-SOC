# `bpred` — 2-bit BHT + BTB branch predictor

File: `rtl/core/bpred.sv`. Golden model: `model/bpred_model.py`.

## 1. What and why

![bpred block diagram](../figures/bpred.svg)

Predicts, in IF, whether the instruction at `pc` is a taken control transfer and where it goes,
so the next PC can be chosen in the same cycle (zero-bubble taken branches).

```
BHT: 256 × 2-bit counters, index pc[9:2]
BTB:  32 entries, index pc[6:2], tag pc[31:7] (25 bits, i.e. no aliasing), target[31:2], uncond
predict_taken = BTB_hit ∧ (uncond ∨ BHT[pc][1])
```

## 2. The 2-bit saturating counter

![BHT counter FSM](../figures/fsm_bht.svg)

States 00 (strong NT), 01 (weak NT), 10 (weak T), 11 (strong T). Update:
`c ← min(c+1, 3)` if taken, `max(c−1, 0)` otherwise; predict taken ⇔ `c ≥ 2`.
Why 2 bits: for a loop of trip count *n* a 1-bit predictor mispredicts twice per loop
execution (exit and re-entry); a 2-bit counter mispredicts only once, since a single not-taken
outcome moves strong-T to weak-T, which still predicts taken:

```
mispredict rate (loop, trip count n):  1-bit = 2/n,   2-bit = 1/n
```

## 3. Why these sizes

* **BTB 32 entries, full tag**: CoreMark/Dhrystone have fewer than 32 hot taken branches. A full
  tag costs 25 bits × 32 in LUT-RAM (cheap) but removes aliasing, so a BTB hit is always the right
  instruction; partial tags would save LUTs but introduce false redirects.
* **BHT 256 entries, separate from the BTB**: direction is learned even for branches not
  (yet) in the BTB, and 256 × 2 bit fits in 8 LUT-RAMs.
* **No RAS** in v1: returns use the BTB's last target, which is correct only when the function
  is called from one site. This explains Dhrystone's 23.8 % mispredict rate; CoreMark (fewer
  calls in the inner loops) shows 11.4 %. A 4-entry RAS is the first v2 improvement.

## 4. Update policy

From EX, once per committed control instruction:
* conditional branch → train the counter;
* taken branch/jump → (re)write the BTB entry with the actual target;
* non-control instruction that hit in the BTB (stale entry after self-modifying code) → invalidate.

Valid bits are reset (so power-up garbage cannot redirect fetch); the counters and payload are not
(prediction-only state — a wrong prediction is merely slow).

## 5. Verification

`test_bpred`: 20 000 lookups/updates over 80 PCs (branch/jump/aliasing mix), every prediction
compared bit-for-bit with `BPredModel` (taken and target). System level: mispredict counters in
the performance report.
