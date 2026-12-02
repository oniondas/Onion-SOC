# v2.1: BTB-missed branches use the BHT (redirect from ID)

## Why

v2 profile of CoreMark: **58 % of all mispredicts were BTB misses**. A conditional
branch whose target is not in the 32-entry BTB is fetched as "not taken"; if it is
taken, EX finds out and redirects, which costs 3 cycles (registered EX redirect).

The BHT (256 two-bit counters) is indexed by the PC alone, so IF reads a direction
for *every* branch, including the ones that missed the BTB. v2 threw that bit away,
because without a BTB hit there was no target to redirect to.

## Idea

The target of a conditional branch does not need the BTB: it is `pc + imm`, and ID
has both. v2 already redirected JAL (and returns, through the RAS) from ID. v2.1 does
the same for a conditional branch that:

* missed the BTB (`!d_q.pred_taken`), and
* has a BHT counter that says taken (`d_q.bht_t`, a new bit carried from IF).

The redirect costs 1 bubble instead of 3. The branch then goes on to EX with "predicted
taken, target pc + imm", so EX checks it like any other prediction: if the BHT was
wrong, EX redirects back to `pc + 4` (3 cycles, same as before the change).

```
IF : BHT read (pc)              → d_q.bht_t
ID : branch && !BTB hit && bht_t → fetch pc + imm, mark the branch predicted-taken
EX : resolve as usual (trains BHT/BTB, so the next time the BTB hits)
```

## What it does not change

* Branches that hit the BTB are unchanged (IF already redirected them).
* The ID redirect port already existed (JAL, RAS); this adds one term to `id_try` and
  one case to the redirect-PC mux. Its priority below the EX redirect is unchanged.

## Alternatives measured and rejected

| Change | CoreMark gain | Why not |
|---|---|---|
| BHT 256 → 1024 entries | 0 % | aliasing is not the problem |
| BTB 32 → 128 entries | +1.0 % | 96 more entries × ~60 flops each on the ASIC build |
| Unregistered EX redirect (v1 style, 2-cycle mispredict) | +1.6 % | puts the branch compare back on the fetch path; judged by post-route timing (RESULTS.md) |
| **ID redirect from BHT (this)** | **+0.7 %** | a few gates |

## Verification

* riscv-tests (branch tests take every condition both ways, with cold and warm BTB),
  trace-compared against the ISS.
* `sw/tests/onion/late_branch.S` case 4: a branch that alternates direction mispredicts
  both ways, which exercises the "BHT wrong → EX corrects" path.
