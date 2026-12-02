# v2.1: late branches (load-fed branches resolved in MEM)

## Why

v2 profile of CoreMark (v2 flags, 10 iterations), stall cycles by cause, with each
load-use stall classified by the instruction that had to wait:

| Load-use consumer | Stall cycles | Share |
|---|---|---|
| conditional branch | 135 327 | 66 % |
| load address (pointer chasing) | 57 640 | 28 % |
| ALU, store data, JALR | 11 012 | 6 % |

A load followed by a branch on the loaded value (`lw a5, 0(a0); beqz a5, …`) is the
inner loop of list traversal, state machines and string handling. In a 5-stage pipe
the branch compares in EX, the load's data exists only at the end of MEM, so every
such pair cost one bubble: 4.2 % of all CoreMark cycles, the largest single loss left
in v2 and not touched by any v2 change.

## Idea

The branch does not need its operands in EX. Its prediction was made in IF, and the
target (`pc + imm`) does not depend on the registers. Only the *direction check* needs
the loaded value, and one cycle later that value is sitting in a flip-flop: when the
branch is in MEM the load is in WB, and `w_q.data` is its aligned, sign/zero-extended
result. So the branch goes on without waiting and is checked one stage later.

```
cycle      t        t+1        t+2
lw        EX        MEM        WB  (w_q.data = loaded value)
beqz      ID        EX         MEM  compare w_q.data, decide, redirect if wrong
Y         IF        ID         EX   (proceeds speculatively, see below)
```

## What has to be true for this to be correct

1. **Direction only.** The target and its comparison with the predicted target are
   computed in EX (`m_q.tgt_ok`). The branch carries `pc + 4` (in `m_q.result`), the
   taken target (`m_q.addr`), the operand that was ready in EX (`m_q.wdata`) and which
   operand is the load's (`late_a`, `late_b`; both for `beq a5, a5`).
2. **A misaligned target cannot happen.** A taken branch to a target that is not 4-byte
   aligned must trap, and trapping needs the direction in EX. `pc` is aligned and
   `imm[0] = 0`, so the target is aligned exactly when `imm[1] = 0`; branches with
   `imm[1] = 1` are excluded in ID and stall as before. Illegal encodings, fetch faults
   and single-step mode are excluded the same way.
3. **The instruction behind the branch (Y) must be undoable.** During the cycle the
   branch is in MEM, Y is in EX, and EX is the commit point of this pipeline. If the
   branch turns out mispredicted, Y must leave no trace. Y may proceed only if its
   whole EX effect is "write the EX/MEM register": an ALU op, Zba/Zbb op, LUI/AUIPC, a
   load, a store, or a multiply, with no prediction attached. Then a mispredict simply
   does not write EX/MEM (`ex_commit_u` includes `!mis_m_u`): a store never reaches the
   D-cache, a load never issues, `minstret` does not count it.
   Everything else waits one cycle in EX (`late_hold`): branches and jumps (they would
   train the predictor and redirect), CSR and system instructions, divides (the divider
   would start), illegal or faulting instructions, and anything the BTB predicted taken.
   This decision uses only EX's flip-flops, so it adds nothing deep to the fetch-hold
   path.
4. **Exceptions and interrupts of Y.** Interrupts and debug halt requests are not taken
   in that one cycle (they are taken on the next instruction). A Y that raises an
   exception (misaligned load or store, the only kind a "simple" Y can raise) is
   flushed and refetched (`y_replay`): if the branch was mispredicted, Y was on the
   wrong path and never traps; if not, Y traps when it reaches EX again.
5. **Predictor training.** The branch trains the BHT/BTB from MEM when it resolves. The
   single update port is free in that cycle, because a Y that would write the predictor
   is held.
6. **Stalls.** If the D-cache stalls, every stage freezes; `w_q` keeps the load's data,
   so the compare is unchanged. The decision is gated with `!g_stall` like every other.

## Cost

* A mispredicted late branch costs 4 cycles instead of 3 (it is detected one stage later).
* Y waits one cycle when it is in the "hold" class (CoreMark: 32 920 holds in 540 889
  late branches at 40 iterations, 6 %).
* Logic: one 32-bit comparator in MEM, five EX/MEM bits, the redirect and predictor-update
  muxes. The new compare starts at a flip-flop (`w_q.data`), so it is shorter than EX's own
  branch path, which starts behind the forwarding mux.

## Verification

* `sw/tests/onion/late_branch.S`, trace-compared against the ISS like the riscv-tests:
  all six conditions taken and not taken with signed/unsigned edge values; operand in
  rs1, rs2 and both; byte/half loads; one Y of every class (ALU, load, store, multiply,
  CSR, JAL, JALR, branch, divide, ECALL); a loop whose branch alternates so it
  mispredicts both ways with a store on the fall-through path (counted in memory); a
  misaligned load behind a taken and a not-taken late branch (trap count 0 and 1); a
  feeding load that misses in the D-cache.
* All riscv-tests (ASIC and FPGA builds), the system tests (demo, FIR, JTAG debug,
  UART boot, CoreMark, Dhrystone).
