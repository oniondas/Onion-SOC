# v2.2: U-mode and PMP (memory protection)

## Why

Until v2.1 the hart had one privilege level, M. Any code could write any address,
reprogram the interrupt controller or the DMA, or turn off the watchdog. That's fine for
one bare-metal program, but not for an RTOS that runs tasks it doesn't trust: a stray
pointer in one task can corrupt the kernel or another task's stack, and nothing traps.

An MCU fixes this with two things: an unprivileged mode for task code, and a memory
protection unit that says which addresses that mode may touch. On RISC-V these are the
standard **U-mode** and **PMP** (Physical Memory Protection), both in the privileged
spec (version 1.12, §3.1 and §3.7). Using the standard instead of an ARM-style MPU means
GCC, Zephyr, FreeRTOS and Spike already know it, and the official riscv-tests check it.

## What was built

| | |
|---|---|
| Privilege modes | M and U (`misa` = 0x4010_1100: RV32 I M U) |
| `mstatus` | MIE, MPIE, **MPP** (WARL {U, M}: S or the reserved encoding read back as U), **MPRV**, **TW** |
| `mcounteren` | CY, TM, IR (whether U may read cycle, time, instret) |
| PMP | 8 entries, `pmpcfg0..1`, `pmpaddr0..7`, 4-byte granularity (G = 0): OFF, TOR, NA4, NAPOT, lock |
| Other PMP CSRs | `pmpcfg2..15`, `pmpaddr8..63` exist and read 0 (the spec requires them to be accessible) |
| New exceptions | instruction access fault (1), load access fault (5), store access fault (7), ECALL from U (8) |
| Debug | `dcsr.prv` is writable; the hart resumes in that mode |

Not built, on purpose: S-mode, `medeleg`/`mideleg`, Smepmp (`mseccfg`), trigger CSRs
(`tselect`/`tdata`), `mcountinhibit`.

### Why 8 entries and 4-byte granularity

An RTOS task needs about four regions (its code, its stack, shared data, and maybe one
peripheral page), and the kernel itself runs in M-mode, which ignores unlocked entries.
8 entries leave room for two task contexts or a guard region; 16 would double the
comparators for nothing an MCU firmware uses. Granularity G = 0 (4 bytes) keeps NA4
available and makes every access fit inside one granule (next section). It also
matches Spike's default, so the two can be compared directly.

## The matching rules, and why the hardware is small

`pmpaddr[i]` holds bits 33:2 of a 34-bit physical address. The SoC's addresses are 32
bits, so the compared value is the word address `w = {2'b00, addr[31:2]}`.

* **TOR**: `pmpaddr[i-1] <= w < pmpaddr[i]` (entry 0's lower bound is 0).
* **NA4**: `w == pmpaddr[i]`.
* **NAPOT**: `pmpaddr = base | (2^k − 1)` (k trailing ones) encodes a region of
  2^(k+3) bytes. `w` matches when it agrees with `y = pmpaddr[i]` on every bit above
  bit k:

  `((w ^ y) & ~m) == 0`, where `m = y ^ (y + 1)`, the k trailing ones plus the zero
  above them.

  `rtl/core/pmp.sv` builds `m` as a prefix-AND (`m[j] = &y[j−1:0]`) instead of an
  incrementer. It's log-depth, and it depends only on the `pmpaddr` flops, so it is
  ready long before the address arrives from the EX adder.

**No partial matches.** The spec says an access that only partly overlaps a region
fails. Here that can't happen: a misaligned load/store traps before the PMP is
consulted, and fetches are 4-byte aligned. So every checked access is aligned and at
most 4 bytes, and lies in exactly one 4-byte granule, which is entirely inside or
entirely outside any region. Checking the word address alone is therefore exact.

**Decision.** The lowest-numbered matching entry wins. If an entry matches, M-mode
is allowed when the entry is unlocked; otherwise the R/W/X bit for the access decides.
If no entry matches, M is allowed and U is denied (the spec's rule when entries are
implemented, even if all are OFF).

**WARL details** (identical in RTL and ISS): a locked entry ignores writes to its cfg
byte and its `pmpaddr`; a locked TOR entry also locks the `pmpaddr` below it (its lower
bound); bits 6:5 read 0; the reserved combination R = 0, W = 1 is stored as W = 0.

## Where the checks sit in the pipeline

* **Fetch, in IF**: `u_pmp_if` checks `pc_f` for X at the current privilege. A denied
  fetch becomes a NOP marked `fault`, exactly like the existing "fetch from
  non-cacheable space" fault, and EX raises cause 1 with `mtval = pc`. The check is
  only consulted when the I-cache has the word, so it stays out of `fetch_ok` and the
  I-cache address path, the historically critical one. Refilling a line the hart may
  not execute is just a harmless read of ROM or SRAM.
* **Loads and stores: checked in EX, trapped in MEM.** `u_pmp_d` checks the address
  from the ALU at the *effective* privilege (MPRV: an M-mode load/store with MPRV = 1
  is checked as MPP). The first version raised the fault in EX, beside the
  misalignment check. The first Vivado run showed what that cost: the comparators
  sit behind the address adder, and in EX their result fed the trap decision and
  everything it fans out to (redirect, CSR updates, pipeline flushes). Fmax fell
  from 63.5 to 55.5 MHz (−18 %). Now EX only registers the result
  (`m_q.pmp_bad`). In MEM a denied access never raises `dc_req`, so a store writes
  nothing and an I/O load has no side effect. MEM then takes the trap with its own
  pc and address and flushes everything younger, the same way a FENCE.I redirect does.
  The instruction had already passed EX's commit point, so `minstret` takes back the
  count it got there. The architectural result is identical to a trap in EX: same
  `mepc`, `mtval` and `mcause`, still below misalignment in priority, and the traces
  still match the ISS. A denied access costs one more cycle, and only when it
  happens. The Vivado run of M2 then showed the misalignment check on the same
  path (MEM forward, address adder, `exc`, pipeline flush), so it moved too
  (`m_q.ls_mis`, same mechanism, misaligned still wins over an access fault).
  `exc` in EX now depends on no load/store address.
* **PMP CSR writes refetch.** The spec requires a PMP change to apply to the next
  instruction. Instructions already fetched were checked with the old rules, so a
  write to `0x3A0..0x3BF` redirects fetch to `pc + 4`, like a mispredict: 3 cycles,
  paid only when firmware reprograms the PMP.

The new privilege state is four flops in `csr.sv` (`priv_m`, `mpp_m`, `mprv`, `tw`).
Trap entry: MPP ← priv, priv ← M. MRET: priv ← MPP, MPP ← U, and MPRV ← 0 if the new mode
isn't M. An M-mode interrupt is always enabled while the hart runs in U, whatever
`mstatus.MIE` says (§3.1.6.1). MRET in U, and WFI in U with TW = 1, are illegal.
U-mode may access only user CSRs (`addr[9:8] = 00`), and the counters only where
`mcounteren` allows. Debug-module CSR accesses always get M rights.

One fix came out of the new tests: a CSR write to either half of `minstret`/`mcycle`
now replaces that cycle's increment, as §3.1.10 says (riscv-tests
`rv32mi-instret_overflow` checks it). v2.1 incremented the low half after a write to
the high half.

## Cost

* **CPI: none.** Both checks run in parallel with existing logic. On the M1 tree CoreMark
  stayed 3.390/MHz (CPI 1.109) and Dhrystone 0.940, cycle for cycle the same as v2.1.
  (The final v2.2 tree measures 3.367 because of the registered crossbar grant in the
  FPGA timing baseline, not because of the PMP; see `docs/v2.2/RESULTS.md`.)
* **Area and timing (Vivado, Arty A7-35T, perf strategy), first version with the
  check in EX:** +2,400 LUTs (11,511 → 13,907, +21 %) and +350 FFs over the same
  tree without PMP. The CSR block grew by 954 LUTs, which includes the comparators
  Vivado folded into it. Fmax fell from 63.5 to 55.5 MHz. That was far over the 3 % budget,
  so the fallback planned here was used: the check moved to MEM (above). The trap target was
  also taken off the EX path in M2 (`docs/v2.2/clic.md`). Final numbers for
  both are in `docs/v2.2/RESULTS.md`.

## Verification

| What | How | Result |
|---|---|---|
| Golden model | `model/iss.py`: privilege, MPP/MPRV/TW, mcounteren, PMP (`pmp_check`), new causes | trace-matched |
| riscv-tests, U-mode | every rv32ui/um/uzba/uzbb test built a second time with `sw/tests/env_p` (the upstream "p" environment's behaviour: PMP grant, MRET into U) | 70/70 pass, traces match |
| riscv-tests, M-mode suite | `rv32mi`: csr, mcsr, illegal, ma_fetch, ma_addr, scall, sbreak, shamt, misaligned l/s, zicntr, instret_overflow, **pmpaddr** | 15/15 (breakpoint skipped: no trigger module) |
| Directed test | `sw/tests/onion/pmp.S`: 11 groups, 18 traps (no-entry deny, TOR/NA4/NAPOT, priority, X-only fetch fault, M ignores unlocked, MPRV, MRET clears MPRV, U CSR/MRET/WFI/counter rules, lock rules incl. TOR lock, PMP refetch) | pass, trace match |
| Unit test | `tb/cocotb/test_pmp.py`: 600 random configurations × 50 addresses near region edges, both modes, R/W/X, vs `pmp_check` | 30 000 checks pass |

Total riscv-tests + directed: 158/158 (v2.1: 72/72).

**What isn't covered yet:** an independent second reference (Spike) and a formal
property for the checker. Both are planned in the v2.2 plan, and both need tools
built on the server rather than in this container.

## Limits, stated plainly

* PMP protects the **hart** only. The DMA engine is a bus master and is not checked,
  so a U-mode task that could program the DMA could bypass the PMP. Firmware must keep
  the DMA (and PMU, CLIC) register pages M-only, which the PMP does with one entry.
  This is the same rule as on any MCU with a non-PMP-aware DMA.
* No S-mode, no virtual memory, no Smepmp.
