# v2 step 2: return-address stack + ID-stage redirect

## What v1 actually lost (measured, not guessed)

The roadmap blamed Dhrystone's 23.8 % mispredict rate on returns going to the BTB's "last
target". A per-instruction mispredict log (`+mplog` plusarg on the Verilator model, sorted with
the decoder's call/return classification) showed something different:

| Mispredict kind (v1 RTL, v2 flags) | Dhrystone | CoreMark (30 it.) |
|---|---|---|
| conditional branch, wrong direction | 4 141 | 145 433 |
| return, **BTB miss** | 6 027 | 7 556 |
| call (JAL ra), **BTB miss** | 3 103 | 10 287 |
| plain JAL, **BTB miss** | 1 521 | 13 100 |
| return, wrong target (BTB hit) | 0 | 0 |

After adding only the RAS the return *targets* were all right, but the mispredict rate fell just
23.8 → 22.2 %, because most control transfers never hit the 32-entry direct-mapped BTB in the
first place (Dhrystone's main loop and procedures alias on `pc[6:2]`).

## The two changes

![branch predictor with RAS](../figures/bpred.svg)

1. **RAS** (4 entries, `bpred.sv`). Push on a committing call (`JAL/JALR` with `rd ∈ {x1,x5}`),
   pop on a committing return (`JALR` with `rs1 ∈ {x1,x5}`, `rd ∉ {x1,x5}`), the RISC-V hint
   convention. Updated at EX commit, not at fetch, so wrong-path instructions cannot corrupt it
   and no checkpoint/repair logic is needed. The price is a visibility gap: a return fetched
   while its call is still in EX would read a stale top, so IF/ID see the stack through a 1-deep
   bypass of the EX instruction (call → top = EX pc+4; return → top = entry below). The only
   remaining gap is a callee whose very first instruction is `ret` (call still in ID): it
   mispredicts and is corrected in EX.
2. **ID-stage redirect** (`core.sv`). A JAL's target (`pc + imm`) and a return's target (RAS
   top) are known in ID. If IF did not predict them, fetch is redirected from ID: the penalty is
   1 bubble instead of 2. The instruction enters EX marked "predicted taken" with that target,
   so the normal EX check still catches a wrong RAS entry. ID redirects only when ID advances
   (no load-use, MDU stall or older redirect), so no extra state is needed.

## Result (same flags as step 1)

| | v1 + step-1 flags | + RAS only | + RAS + ID redirect |
|---|---|---|---|
| Dhrystone mispredict rate | 23.8 % | 22.2 % | **6.2 %** |
| Dhrystone DMIPS/MHz (strict) | 0.855 | 0.861 | **0.889** (+4.0 %) |
| CoreMark mispredict rate | 11.0 % | 11.0 % | 9.1 % |
| CoreMark/MHz | 2.966 | 2.985 | **2.996** (+1.0 %) |
| Core synth area (Sky130 HD, `syn/area_sky130.sh`) | 237 461 µm² | | 249 731 µm² (+5.2 %) |
| Flops | 4 413 | | 4 630 (+217) |

Bluntly: Dhrystone +4 % (the roadmap guessed +6–7 %), CoreMark +1 %, for 5 % more area.
The area is RAS (120 flops), the per-entry return flag in the BTB, and the ID-stage adder/mux.
Timing impact (new `ras_top` → ID adder → I-cache address mux) is checked post-route in the
OpenLane batch; not claimed here.

Verification: `test_bpred` now drives calls, returns and the EX bypass at random against
`BPredModel` (20 000 steps, prediction target and `ras_top_o` compared every cycle);
riscv-tests 50/50 in ISS lockstep; CoreMark CRCs; demo and UART boot.
