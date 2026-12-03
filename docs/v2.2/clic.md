# v2.2: CLIC, a priority interrupt controller

## Why

Until v2.1 the hart had the three standard machine interrupts (software, timer,
external) and a small PLIC-like controller behind MEI. Every peripheral
interrupt came in through one cause, ran one handler, and that handler had to
read a claim register to find the source. Nothing could preempt anything else.
An RTOS on such a chip pays for it twice. A UART byte waits behind a slow DMA
handler, and every interrupt costs a software dispatch before useful work
starts.

An MCU solves this with a vectored, prioritised controller: the Cortex-M NVIC.
The RISC-V version of that is the **CLIC** (Core-Local Interrupt Controller,
"Smclic" plus "Smclicshv", draft v0.9). Each interrupt gets its own level, priority,
enable, trigger type and an optional hardware vector. A higher level preempts a
lower one, and back-to-back interrupts are served without leaving the handler.
The draft is not ratified yet. It is what the GCC and LLVM `interrupt` attributes,
Zephyr and FreeRTOS ports target, and it is the closest standard thing to an
NVIC. That makes it a better choice than inventing a controller.

## What was built

| | |
|---|---|
| Interrupts | 32 IDs. 3/7/11 are the classic MSI/MTI/MEI (MEI is still the v1 controller's output). 16–23 are UART, GPIO, SPI, accelerator, I2C, PWM, watchdog, DMA. The rest are software-only |
| Per interrupt | `clicintip` (pending), `clicintie` (enable), `clicintattr` (shv, edge/level, polarity), `clicintctl` (3 implemented bits: 8 levels/priorities) |
| Level / priority split | `cliccfg.mnlbits` (0–8): how many `clicintctl` bits are level; the rest are priority |
| CSRs | `mtvec.mode = 11` selects CLIC mode, `mtvt`, `mnxti`, `mintthresh`, `mscratchcsw`, `mscratchcswl`, `mintstatus`; CLIC fields in `mcause` (`minhv`, `mpp`, `mpie`, `mpil`) |
| Hardware vectoring | `shv = 1`: the hart reads `mtvt[id]` and jumps to the handler it points to |
| Tail chaining | `mnxti`: claim the next pending interrupt from inside a handler, without a trap exit/entry |
| Address | `0x2002_0000`, 8 KB (the CLIC layout: `cliccfg` at 0, per-interrupt words at `0x1000 + 4·id`) |
| Compatibility | `mtvec.mode = 00/01` behaves exactly as v2.1 (CLINT mode). The demo and every older test run unchanged |

Not built, on purpose: S/U-mode interrupt levels (`nmbits = 0`: every interrupt
is an M-mode interrupt, which is all an M + U MCU needs), `mintstatus.uil/sil`,
and selective hardware vectoring for exceptions (the draft doesn't have it either).

### Why 3 ctl bits

Eight levels (or 4 levels × 2 priorities, or 2 × 4) is what MCU firmware
uses. Cortex-M0+ has 4 priority levels and M3/M4 parts usually ship with 8 or 16.
Each extra bit adds a bit to every comparator in the arbitration tree (below).
The other 5 bits of `clicintctl` read as 1, as the spec requires, so software
written for 8 bits works unchanged.

## The maths

**Level.** `clicintctl` is 8 bits, of which the top 3 are stored. With
`mnlbits = L`, the top L bits are the level and the remaining bits are the
priority. Unimplemented bits read 1, so the 8-bit level is

`level = (ctl8 & lmask) | ~lmask`, with `ctl8 = {ctl[2:0], 11111}` and
`lmask = ~(0xFF >> L)` (L ones at the top).

`mnlbits = 0` makes every level 255. Everything is then one level, ordered only by
priority, and nothing preempts anything.

**Arbitration.** The winner is the largest key `{ip & ie, ctl[2:0], id}` (9 bits).
Comparing `ctl` as one number compares level first and priority second, because
the level is the top bits of `ctl` whatever L is. The id breaks ties (higher id
wins, as the draft says). So arbitration does not depend on `mnlbits` at all, and
`mnlbits` only changes the *level* reported to the core. A 32-leaf binary max
tree is 5 levels of 9-bit compare + mux, followed by a register. The core sees
a winner that is one cycle old, so the tree never shares a timing path with
the core.

**Taking an interrupt.** The core takes the winner when

`level > max(mintstatus.mil, mintthresh)` and (`mstatus.MIE` or the hart is in U-mode).

On the trap: `mcause.mpil ← mil`, `mil ← level`, `mpie ← mie`, `mie ← 0`. MRET restores
`mil ← mpil`. A handler that sets MIE again can therefore only be preempted
by a strictly higher level. An equal level waits, whatever its priority. This is
the NVIC's "preemption level vs sub-priority" rule, and test 5 below checks it.

**mnxti.** `csrrci a0, mnxti, 8` (or `csrrsi … 8`) returns
`mtvt + 4·id` if the current winner is non-vectored and its level is above
`max(mpil, mintthresh)`. It is compared with `mpil`, the level of the interrupted
context, not `mil`, so a handler keeps claiming everything that could have
interrupted the original code. A claim sets `mil ← level`, `mcause.code ← id`
and acknowledges an edge-triggered interrupt. With nothing to claim it returns
0. The `mstatus.MIE` side effect of the immediate happens either way.

## Where it sits in the core

* **Common entry.** In CLIC mode, exceptions and non-vectored interrupts go to
  `mtvec & ~0x3F`, which is the same path as a direct `mtvec`.
* **Hardware vectoring.** The trap redirects fetch to `mtvt + 4·id`, the table.
  The word that comes back is a pointer, not an instruction. A small state machine
  in `core.sv` (`vf_*`) captures it into `vf_tgt_q` and redirects fetch once
  more, to the handler. The table word is registered instead of being used straight
  from the I-cache output, so the I-cache data never feeds the I-cache address.
  That path was the v1 critical path. Cost: 2 cycles more than a jump to a fixed
  vector. In exchange the handler is reached with no software dispatch at all.
* **The table is read by the fetch side.** It goes through the I-cache and the PMP
  X check, the same as code. Firmware that writes a table entry must execute
  `FENCE.I` afterwards, the same as after writing code, because the D-cache is
  write-back and the I-cache doesn't snoop it. The draft leaves this to the
  implementation. Ours is the simplest choice and costs nothing in hardware.
* **A table fetch that faults** (PMP, or a table in non-executable space) raises
  an instruction access fault with `mepc` = the table entry and
  `mcause.minhv = 1`. A later MRET with `minhv = 1` retries the table fetch
  instead of returning to `mepc`. That is the draft's mechanism for resuming
  after the fault is fixed, and the CLIC test checks both halves.
  The interrupted context's `mepc` is lost in this case, as the draft's design
  accepts. Firmware avoids it by keeping the table in executable memory.
* **Acknowledge.** The core acknowledges the id it takes with `shv = 1`, or the id
  it claims with `mnxti`. An edge-triggered pending bit clears at the end of
  that cycle. Because the winner is registered, the controller masks
  `irq_valid` for one cycle after any acknowledge, so the core can't take the
  same interrupt twice from a stale winner. Level-triggered sources are cleared
  by the handler at the device, as on any CLIC.
* **Trap target off the EX path.** Part of this milestone, after the FPGA
  timing runs found it: the trap target used to go through `mtvec + 4·cause`
  and a mux selected by `exc`. Whether the instruction in EX raises an
  exception is known late, because the misalignment and PMP checks are behind
  the address adder. Now `csr.sv` computes the exception target and the
  interrupt target separately from flops only. EX registers the
  no-exception target, two small flops (`exc_ovr_q`, `exc_pc_q`) record an
  exception override, and fetch picks between registered values the next
  cycle. `exc` now ends at single-bit flops instead of a 32-bit target mux.
  CPI is unchanged (the selection happens in the cycle that already existed
  between the redirect and the fetch).

## Latency

Measured on the full SoC by the CLIC test, from the `csrr mcycle` just before
the store that pends an edge interrupt to the first instruction of the handler.
The time includes the store's trip over the bus to the controller:

| Path | Cycles |
|---|---|
| Common entry (non-vectored, also the CLINT-mode path) | 10 |
| Hardware-vectored, straight into the C handler | 12 |

The common entry reaches `clic_base` 2 cycles sooner but still has to save
registers and run `mnxti`, `lw` and `jalr` before the handler starts. The vectored
path reaches the handler itself. The handler must be a full interrupt function
(`__attribute__((interrupt))`, which saves only the registers it uses).

## Verification

| What | How | Result |
|---|---|---|
| Golden model | `model/iss.py`: CLIC CSRs, `mcause` fields aliased to `mstatus`, `mnxti` read/write rules, `mil`/`mpil` on trap and MRET, CLIC-mode `mtvec` WARL | trace-matched (riscv-tests, `csr_all`) |
| Unit test | `tb/cocotb/test_clic.py`: 150 random configurations (mnlbits 0–15, ctl, enable, pending, shv) vs a Python model of the winner and its level. Level/edge/polarity pending rules over 300 random source steps. Acknowledge clears and masks one cycle | pass |
| System test | `sw/clictest`: register map and WARL; latency; nesting (higher level preempts, equal waits); tail chaining (3 interrupts, 1 trap entry, order by level then id); `mintthresh`; `mnlbits = 1` priority vs level; timer as a level-triggered vectored input (each tick taken exactly once); WFI wake with MIE = 0; table-fetch fault with `minhv`; MRET through the table | 23/23 checks, both models |
| Regression | riscv-tests (158), all system tests, CoreMark/Dhrystone, all cocotb, on the ASIC-style and FPGA-style models | `scripts/regress_all.sh` |

## Limits, stated plainly

* It follows a **draft**. If the ratified Smclic changes register offsets or CSR
  numbers, the firmware header and `csr.sv` must follow. The structure (levels,
  `mnxti`, the table) has been stable across drafts since 2019.
* The table is fetched through the I-cache: `FENCE.I` after writing it (above).
* `nmbits = 0`: no per-interrupt privilege. A U-mode task can't own an
  interrupt, so its handler always runs in M (as in the PMP design, the kernel
  owns the controller, and PMP keeps its register page M-only).
* Level-triggered sources: the winner is one cycle stale. If a handler clears its
  device and executes MRET in the very next cycle, the old winner could be taken
  once more. In practice there are always several instructions between the
  device write and the MRET (the store has to reach the device over the bus first).
  The timer test checks the tight case: 3 ticks, each taken exactly once.
