# Architecture {#arch}

![The whole SoC: core, four AXI masters, the interconnect, fourteen slaves, interrupts, JTAG, pins and reset.](../../figures/soc_top.svg){.full}

OnionSoC is a single-core microcontroller-class SoC. Every RTL line is hand-written
SystemVerilog, and every block followed the same flow: a Python reference model first, then the
RTL, then a cocotb test that checks the RTL against the model.

## Goals and how v2.1 stands against them

| Goal (set for v1) | v2.1 |
|---|---|
| RV32IM, 5-stage, in order | RV32IM + Zba + Zbb + Zicsr + Zifencei, 5 stages |
| CPI ≤ 1.3 on CoreMark | 1.110 (published build), 1.101 (same binary) |
| 100 MHz on an FPGA | not measured on an FPGA (no Vivado run, no board) |
| < 15 k LUTs on Artix-7 | 11 344 logic LUTs + 789 LUT-RAM ≈ 12.1 k |
| > 90 % coverage | 98.1 % line; toggle 90.1 % raw (just above), 97.8 % with exclusions |
| riscv-tests pass | 72/72, every retired instruction matched against the ISS |

## Memory map

| Base | Size | Block | Cached | Interrupt (INTC source) |
|---|---|---|---|---|
| `0x0000_0000` | 4 KB | Boot ROM (reset vector) | yes | |
| `0x1000_0000` | 64 KB | SRAM | yes | |
| `0x2000_0000` | 4 KB | UART | no | 1 |
| `0x2000_1000` | 4 KB | GPIO, 32 pins | no | 2 |
| `0x2000_2000` | 4 KB | Timer (`mtime`, `mtimecmp`, `msip`) | no | `mip.MTIP`, `mip.MSIP` |
| `0x2000_3000` | 4 KB | SPI master | no | 3 |
| `0x2000_4000` | 4 KB | Interrupt controller | no | drives `mip.MEIP` |
| `0x2000_5000` | 4 KB | MAC accelerator | no | 4 |
| `0x2000_6000` | 4 KB | I²C master | no | 5 |
| `0x2000_7000` | 4 KB | PWM, 4 channels | no | 6 |
| `0x2000_8000` | 4 KB | Watchdog | no | 7 |
| `0x2000_9000` | 4 KB | DMA, 2 channels | no | 8 |
| `0x2000_F000` | 4 KB | Simulation control (exit code, fast putc) | no | |
| `0x2001_0000` | 8 KB | Scratchpad, shared by CPU, DMA and accelerator | no | |

Cacheability is a pure function of `addr[31:29]` (`000` = cached), so the cache-control decision
is a 3-bit compare. Each slave is selected by one AND-compare,
$(\text{addr} \mathbin{\&} \text{MASK}_s) = \text{BASE}_s$; an address that matches nothing gets
`DECERR` from the interconnect's default slave, so a wild pointer cannot hang the bus.

AXI masters: M0 D-cache, M1 I-cache, M2 DMA, M3 debug system-bus access.

## Clocks, resets and clock-domain crossings

* **One functional clock**, `clk`. UART baud, SPI SCK, I²C SCL and PWM periods come from counters
  and clock enables, never from derived clocks.
* **Gated clocks** exist only inside the core: 86 integrated clock gates (chapter
  [Clock gating](#cg)), each one a latch-based ICG cell, so every gated clock is a delayed copy
  of `clk` and stays in the same timing domain. The FPGA build removes them.
* **JTAG `TCK`** is the only asynchronous clock. Only the DTM's TAP runs on it, and it crosses into
  `clk` through a toggle handshake (chapter [Debug](#debug)).
* **Reset.** The asynchronous, active-low pin passes two flops and becomes `por`. Every other flop
  uses `rst = por | watchdog reset | ndmreset`, registered so that no reset path is combinational.
  `por` alone resets the watchdog and the debug logic, so the watchdog's cause register survives
  its own bite and a debugger stays connected through a target reset. Reset release is
  synchronous to `clk`, so no flop sees it near a clock edge (no recovery/removal problem).
  Large RAM arrays and datapath registers are not reset (smaller and faster); only control state is.
* **Asynchronous inputs** (`uart_rx`, `spi_miso`, the 32 GPIO inputs, I²C `scl`/`sda`) pass a
  2-flop synchroniser. Each is a single-bit level, so a 2-flop synchroniser is the correct
  structure. Its mean time between failures is

  $$\text{MTBF} = \frac{e^{t_r/\tau}}{T_w \, f_{clk} \, f_{data}}$$

  With a full 10 ns period of resolution time and $\tau \approx 50$ ps, $t_r/\tau \approx 200$:
  the MTBF is astronomically large. A single flop has $t_r \approx 0$ and would not be safe.

## The design decisions that shape everything else

| Decision | Alternative | Why this one |
|---|---|---|
| Traps committed in EX | commit in WB | nothing older than EX can fault, so EX commit is precise without a reorder buffer |
| BTB lookup in IF, same cycle as the I-cache | predict in ID | zero-bubble taken branches; IF has slack because the I-cache tag compare uses registered RAM outputs |
| Registered EX redirect (v2) | unregistered (v1) | removes the branch compare from the next-PC → I-cache address path; costs one cycle per mispredict |
| Late branches (v2.1) | stall on load → branch | removes 66 % of load-use stalls at the cost of one comparator in MEM |
| Write-back D-cache | write-through | stores are about 10 % of instructions; write-through would add ≈ 0.2 CPI |
| Shared-path interconnect | full crossbar | one in-order core: the caches and DMA rarely want the bus in the same cycle |
| Clock gates per register group | per-flop enable muxes | −80 % clock-pin energy and less area (86 ICGs replace ~4 300 muxes) |
| Iterative divider | radix-4 SRT | divides are rare in CoreMark; Dhrystone pays for it (listed in the roadmap) |

# Core: the five-stage pipeline {#core}

![The v2.1 core datapath: forwarding, the ID, EX and MEM redirects, the late-branch check and the split multiplier. Blocks tagged v2.1 are new or changed in this release.](../../figures/core_pipeline.svg){.full}

| Stage | Work | Pipeline register |
|---|---|---|
| IF | PC, BHT/BTB/RAS lookup, I-cache tag compare (RAM read at the previous edge) | `d_q` |
| ID | decode, register read with write-through, load-use detection, **ID redirect** | `e_q` |
| EX | forwarding, ALU, BMU, multiplier tree, divider, branch resolution, CSR, **commit point** for exceptions and interrupts, D-cache index | `m_q` |
| MEM | D-cache hit or store, load alignment, **MUL final add**, **late-branch check**, FENCE.I | `w_q` |
| WB | register write, retirement trace | |

Why five stages: a 3-stage design puts decode, execute and memory access in fewer, longer
cycles and loses Fmax; a superscalar or out-of-order design costs area and verification effort
that a microcontroller-class core does not repay. Five stages give a CPI near 1 with a short
cycle.

## Data hazards: when forwarding is enough

Let a producer P be $d$ stages ahead of a consumer C. ALU results exist at the end of EX.
With two forwarding sources into EX (the MEM register and the WB register), every distance
$d \ge 1$ is covered:

```
fwd_a = (MEM.rf_we and MEM.rd = rs1 and MEM can forward) ? MEM.result
      : (WB.rf_we  and WB.rd  = rs1)                     ? WB.data
      :  ID/EX.rs1_val                                     (x0 reads as 0)
```

MEM has priority because it holds the younger producer. Distance 3 (producer in WB while the
consumer is in ID) is closed by the register file's write-through. "MEM can forward" is false for
loads and for MULH/MULHSU/MULHU, whose results only exist at the end of MEM; a MUL's low word
can forward (section [Execution units](#units)).

**Load-use.** A load's data exists one stage later than an ALU result, so a consumer directly
behind it has to wait:

$$\text{ld\_use} = \text{EX.is\_load} \wedge \text{EX.rd} \ne 0 \wedge
  (\text{ID.rs1} = \text{EX.rd} \vee \text{ID.rs2} = \text{EX.rd}) \wedge \neg\,\text{late\_ok}$$

IF and ID hold, EX gets a bubble, and the value then forwards from WB. In v2.1 the same rule
covers MULH\*, and `late_ok` exempts a conditional branch that can be resolved late.

**Operand refresh while EX is held.** When EX is frozen (divider busy), the producers in MEM and
WB keep moving, so a value forwarded in this cycle could disappear in the next. The EX register
therefore re-captures the forwarded operands every held cycle. This is a classic first-pipeline
bug; riscv-tests (divides after loads) and CoreMark cover it.

## Control hazards and their cost

Three places can redirect fetch, each as early as the information allows:

| Redirect | Where | Cost | Used for |
|---|---|---|---|
| IF (predictor) | IF | 0 | BTB hit: taken branches and jumps the BTB knows |
| ID redirect | ID | 1 cycle | JAL, returns (RAS), and (v2.1) a conditional branch that missed the BTB but whose BHT counter says taken |
| EX redirect, registered | EX → next cycle | 3 cycles | any mispredict, traps, MRET |
| MEM redirect | MEM | 4 cycles (late branch); FENCE.I | a mispredicted late branch; FENCE.I completion |

A branch mispredicts in EX when

$$\text{mis} = \text{is\_ctrl} \;?\; (t \ne \hat t) \vee (t \wedge \text{target} \ne \widehat{\text{target}}) \;:\; \hat t$$

where $\hat t$ is the predicted direction; the last term catches a stale BTB entry on a
non-branch. Since v2 the EX redirect is registered: in v1 the post-route critical path was
forwarding → branch compare → mispredict → next-PC mux → I-cache RAM address (36 to 38 logic
levels, 11.0 of 12.5 ns at tt). Registering cuts that path after the compare, for one extra
cycle per mispredict (2 → 3). It gained no Fmax in v2 because the single-cycle multiplier sat
right behind it; v2.1 removed the multiplier from that path.

The expected penalty per instruction is
$\text{CPI}_{br} = f_{br} \cdot m \cdot p$ with branch frequency $f_{br}$, mispredict rate $m$
and penalty $p$. This is why v2.1 attacked $m$ (BHT on BTB misses) and the load-use stalls in
front of branches, rather than $p$.

## Late branches (v2.1)

v2 profile of CoreMark (v2 flags), every load-use stall classified by the instruction that waited:

| Load-use consumer | Stall cycles | Share |
|---|---|---|
| conditional branch | 135 327 | 66 % |
| load address (pointer chasing) | 57 640 | 28 % |
| ALU, store data, JALR | 11 012 | 6 % |

A load followed by a branch on the loaded value (`lw a5,0(a0); beqz a5,…`) is the inner loop of
list traversal, state machines and string handling. It cost 4.2 % of all CoreMark cycles, the
largest single loss left in v2.

**Idea.** The branch does not need its operands in EX. Its prediction was made in IF, and its
target $pc + imm$ does not depend on registers. Only the direction check needs the loaded value,
and one cycle later that value sits in a flip-flop: when the branch is in MEM the load is in WB,
and `w_q.data` is its aligned, extended result.

```
cycle      t        t+1        t+2
lw        EX        MEM        WB   (w_q.data = loaded value)
beqz      ID        EX         MEM  compare w_q.data, decide, redirect if wrong
Y         IF        ID         EX   (proceeds speculatively)
```

**What has to hold for this to be correct.**

1. *Direction only.* The target and its comparison with the predicted target are computed in EX.
   The branch carries $pc + 4$, the taken target, the operand that was ready in EX, and which
   operand is the load's.
2. *No misaligned target.* A taken branch to a misaligned target must trap, and trapping needs the
   direction in EX. $pc$ is aligned and $imm[0] = 0$, so the target is aligned exactly when
   $imm[1] = 0$. Branches with $imm[1] = 1$, illegal encodings, fetch faults and single-step mode
   are excluded in ID and stall as before.
3. *The instruction behind the branch (Y) must be undoable.* While the branch is in MEM, Y is in
   EX, the commit point. Y may go on only if its whole EX effect is "write the EX/MEM register":
   ALU, Zba/Zbb, LUI/AUIPC, load, store or multiply with no prediction attached. A mispredict then
   simply does not write EX/MEM: a store never reaches the D-cache, a load never issues and
   `minstret` does not count it. Everything else (branches, jumps, CSR, system, divide, faulting
   instructions, BTB-predicted-taken instructions) waits one cycle (`late_hold`). That decision
   uses only EX's own flip-flops, so it adds nothing deep to the fetch-hold path.
4. *Exceptions and interrupts of Y.* Interrupts and debug halt requests are not taken in that
   cycle. A Y that raises an exception (a misaligned load or store) is flushed and refetched: on
   the wrong path it never traps, on the right path it traps when it reaches EX again.
5. *Predictor training.* The branch trains the BHT/BTB from MEM; the single update port is free in
   that cycle because a Y that would write the predictor is held.
6. *Stalls.* If the D-cache stalls, every stage freezes and `w_q` keeps the loaded value, so the
   compare does not change.

**Cost.** A mispredicted late branch costs 4 cycles instead of 3. Y waits one cycle when it is in
the hold class: on CoreMark, 32 920 holds in 540 889 late branches (6 %). The logic is one
32-bit comparator in MEM, five EX/MEM bits and the redirect and update muxes. The new compare
starts at a flip-flop (`w_q.data`), so it is shorter than EX's own branch path, which starts
behind the forwarding mux.

**Result.** CoreMark 3.251 → 3.389, Dhrystone 0.903 → 0.940. CoreMark load-use stalls in the
v2.1 published build: 280 680 cycles.

## Stall and flush priority

```
1. D-cache not ready in MEM            freeze all stages, bubble into WB
2. MEM redirect (late branch, FENCE.I) flush IF/ID/EX, redirect
3. EX redirect (mispredict, trap, MRET)
4. divider busy                        hold IF/ID/EX, bubble into MEM
5. late_hold                           hold EX behind a late branch
6. load-use                            hold IF/ID, bubble into EX
7. I-cache miss                        bubble into ID
   debug halt request                  hold ID, drain, freeze
```

**Critical-path fix kept from v1.** The I-cache address is driven by stall-independent versions
of every redirect decision. The architectural PC still holds during a stall; if the D-cache
stalls, the I-cache has read a speculative index, sees the mismatch and the core holds one cycle.
This takes the D-cache hit logic out of the I-cache address path. Measured CPI cost on CoreMark:
below 0.001.

## Precise traps

![Trap and interrupt-enable state (mstatus.MIE / MPIE).](../../figures/fsm_trap.svg){.half}

EX is the commit point. Instructions older than EX cannot fault (misalignment is detected in EX,
bus errors are not reported), so killing EX and everything younger gives precise exceptions
without a reorder buffer:

```
take_trap = EX.valid and not stalled and (exception or (mstatus.MIE and |(mip & mie)))
mepc <- EX.pc, mcause <- {irq, code}, mtval <- tval, MPIE <- MIE, MIE <- 0
pc   <- mtvec.BASE (+ 4 * cause for vectored interrupts)
```

Exception priority inside one instruction follows the privileged spec: fetch access fault,
illegal instruction, ECALL/EBREAK, misaligned jump target, misaligned load/store. Interrupt
priority is MEI > MSI > MTI. CSR writes happen in EX in program order, so there is no CSR hazard.

![Pipeline timing: a load-use stall followed by a mispredicted branch.](../../figures/wave_pipeline_hazards.svg){.full}

# Branch prediction {#bpred}

![Branch predictor: BHT, BTB and return-address stack, lookup in IF and update from EX or MEM. v2.1 carries the BHT bit to ID for BTB misses.](../../figures/bpred.svg){.full}

```
BHT: 256 x 2-bit counters, index pc[9:2]
BTB: 32 entries, index pc[6:2], full tag pc[31:7], target[31:2], unconditional, return flags
RAS: 4 entries, pushed by calls, popped by returns, updated at EX commit
predict_taken (IF) = BTB_hit and (unconditional or BHT[pc][1])
```

## The 2-bit counter

![2-bit saturating branch-history counter.](../../figures/fsm_bht.svg){.half}

States 00 (strong not-taken) to 11 (strong taken); $c \leftarrow \min(c+1, 3)$ when taken,
$\max(c-1, 0)$ otherwise; predict taken when $c \ge 2$. For a loop of trip count $n$ a 1-bit
predictor mispredicts twice per loop execution (exit and re-entry) and a 2-bit counter once,
because a single not-taken outcome only moves strong-taken to weak-taken:

$$m_{1\text{-bit}} = \frac{2}{n}, \qquad m_{2\text{-bit}} = \frac{1}{n}$$

## Why these sizes

* **BTB, 32 entries, full tag.** A full tag removes aliasing, so a hit is always the right
  instruction; partial tags would save bits but cause false redirects.
* **BHT separate from the BTB.** Direction is learned even for branches that are not in the BTB.
  v2.1 is what finally uses that.
* **Sizes were measured, not guessed.** In v2.1, BHT 256 → 1 024 gave 0 % (aliasing is not the
  problem) and BTB 32 → 128 gave +1.0 % CoreMark for about 5.8 k more flops on the ASIC.

## Return-address stack and ID redirect (v2)

A per-instruction mispredict log of v1 showed that the problem was not wrong return targets but
**BTB misses**: most control transfers never hit the 32-entry direct-mapped BTB, because
Dhrystone's main loop and procedures alias on `pc[6:2]`.

| v1 mispredict kind (v2 flags) | Dhrystone | CoreMark |
|---|---|---|
| conditional branch, wrong direction | 4 141 | 145 433 |
| return, BTB miss | 6 027 | 7 556 |
| call (JAL ra), BTB miss | 3 103 | 10 287 |
| plain JAL, BTB miss | 1 521 | 13 100 |
| return, wrong target (BTB hit) | 0 | 0 |

v2 therefore added both a 4-entry RAS (push on a call, `rd ∈ {x1, x5}`; pop on a return,
`rs1 ∈ {x1, x5}`) and an ID-stage redirect: a JAL's target $pc + imm$ and a return's target (the
RAS top) are known in ID, so a jump IF did not predict costs 1 cycle instead of 3. The RAS is
updated at EX commit, so wrong-path instructions cannot corrupt it and no checkpoint or repair
logic is needed; IF and ID see it through a 1-deep bypass of the EX instruction. Dhrystone's
mispredict rate fell from 23.8 % to 6.2 % (RAS alone: 22.2 %).

## BHT direction on a BTB miss (v2.1)

In v2, **58 % of all CoreMark mispredicts were BTB misses**: a conditional branch whose target is
not in the BTB is fetched as not-taken, and if it is taken EX redirects (3 cycles). But IF reads
the BHT for every PC, including BTB misses, and v2 threw that bit away because there was no
target to go to.

The target of a conditional branch does not need the BTB: it is $pc + imm$, and ID has both.
v2.1 carries the BHT bit to ID and redirects from ID when the branch missed the BTB and its
counter says taken. The cost is 1 cycle instead of 3; the branch then goes to EX marked
"predicted taken, target $pc + imm$", so a wrong BHT guess is caught and corrected in EX exactly as
before. Logic cost: one term in the ID-redirect condition and one case in the redirect-PC mux.

| Change | CoreMark gain | Cost |
|---|---|---|
| ID redirect from the BHT (taken) | +0.7 % | a few gates |
| BTB 32 → 128 entries | +1.0 % | ~5.8 k flops (ASIC) |
| BHT 256 → 1 024 | 0 % | |
| Unregistered EX redirect | +1.6 % (at that step) | decided by layout timing |

**Update policy.** A conditional branch trains its counter, a taken branch or jump writes its BTB
entry, and a non-control instruction that hit in the BTB (a stale entry) invalidates it. Valid
bits are reset; counters and payload are not (a wrong prediction is only slow).

**Verification.** `test_bpred`: 20 000 random lookups and updates over a branch/jump/call/return
mix, prediction, target and RAS top compared with `BPredModel` every cycle. System level:
riscv-tests with cold and warm BTB, and a late-branch test case whose branch alternates so it
mispredicts both ways.

# Execution units {#units}

![ALU, bit-manipulation unit, split multiplier and divider.](../../figures/alu_mdu.svg){.full}

## Decoder

Purely combinational: a 32-bit instruction becomes one control bundle (ALU/BMU op, operand
sources, immediate, multiply/divide/CSR op, load/store size, branch type, `uses_rs1/rs2`,
`rf_we`, `illegal`, system flags). The pipeline register carries the bundle unchanged, so a new
instruction only touches the decoder. `rf_we` is cleared when `rd = x0`.

The immediates use bit 31 as the sign bit in every format, so sign extension is a fan-out of one
wire, never a mux:

```
I: {20{i31}, i[31:20]}                       S: {20{i31}, i[31:25], i[11:7]}
B: {19{i31}, i31, i7, i[30:25], i[11:8], 0}  U: {i[31:12], 12'b0}
J: {11{i31}, i31, i[19:12], i20, i[30:21], 0}
```

Every field combination outside the ISA tables sets `illegal`. `test_decoder` sweeps all 128
opcodes × 8 funct3 × the funct7 values (Zb values included) against the ISS, then checks
immediates and register fields of 5 000 random legal instructions. That sweep found a real ISS
bug (reserved FENCE funct3 accepted), which was fixed in the model.

## Register file: two builds from one source

32 × 32 bits, two read ports, one write port, write-through:
$\text{rd} = (\text{we} \wedge \text{wa} = \text{ra}) \;?\; \text{wd} : \text{mem}[\text{ra}]$.
The write-through closes the distance-3 hazard without a WB → ID forwarding path. x0 is masked on
read and never written.

* **ASIC build.** Each of the 31 words is a flop group behind its own clock gate,
  `en = we ∧ wa = i`. That is what saves clock power (chapter [Clock gating](#cg)).
* **FPGA build (v2.1).** v2 used the same per-word form on the FPGA, where the gates become flop
  enables and synthesis can no longer see a memory: 992 flops plus two 32:1 read muxes per bit.
  v2.1 writes a plain array with one synchronous write and asynchronous reads under
  `ifdef ONION_NO_CG`, which maps to RAM32M LUT-RAM. The BTB (`{tag, target, flags}` per entry;
  only valid bits stay in flops because they need a reset) and the 256 × 2-bit BHT get the same
  treatment.

| Whole SoC, Artix-7 | v2 | v2.1 |
|---|---|---|
| Logic LUTs | 13 916 | 11 344 (−18 %) |
| Flip-flops | 8 338 | 5 030 (−40 %) |
| LUT-RAM cells | 688 | 789 |

The ASIC netlist is unchanged (the `else` branch is the v2 code). The ISA and system tests run on
both builds.

## ALU: one adder, one shifter

```
sum  = {0,a} + {0, sub ? ~b : b} + sub          33 bits; sub for SUB, SLT, SLTU
SLTU = not sum[32]                              carry-out 0 <=> borrow <=> a < b unsigned
SLT  = (a[31] != b[31]) ? a[31] : sum[31]        signs differ: the negative one is smaller
SRL/SRA = $signed({fill, a}) >>> b[4:0],  fill = SRA and a[31]
SLL  = rev(SRL(rev(a)))                          bit reversal is free wiring
```

One adder serves four operations (saving two 32-bit comparators), and the bit-reversal trick
lets SLL reuse the right shifter instead of a second 32 × 5 barrel shifter.
`test_alu`: all ops × 11 × 11 corner values plus 20 000 random vectors against `model/rv32.py`.

## Bit-manipulation unit (Zba, Zbb; v2)

`sh1add/sh2add/sh3add`, `andn/orn/xnor`, `clz/ctz/cpop`, `min/max[u]`, `sext.b/h`, `zext.h`,
`rol/ror/rori`, `orc.b`, `rev8`. A separate unit whose result joins only the EX result mux,
because the ALU output also forms the load/store address and nothing may be added in front of
it. MIN/MAX reuse the branch comparator; ROL/ROR share one 64-bit funnel shifter; CTZ is CLZ of
the bit-reversed operand; SH\*ADD has its own adder. Measured: CoreMark +2.3 % (instruction count
−3.6 %), core area +0.9 %. `test_bmu` and the 21 Zba/Zbb riscv-tests check it.

## Split multiplier (v2.1)

![Booth radix-4 and carry-save reduction in EX, the 64-bit final add in MEM, and the separate 32-bit add that forwards MUL's low word.](../../figures/mul_split.svg){.full}

**Why.** v2 made multiplies single-cycle by putting a whole 33 × 33 multiplier in EX:

```
forwarding mux -> partial products -> reduction tree -> 64-bit carry-propagate add -> flop
```

A logic-level walk of the v2 Sky130 netlist gave **67 levels** on that path and 51 on the next.

**One product for four instructions.** Both operands are extended to 33 bits, with the sign bit
for a signed operand and 0 for an unsigned one. Then one signed product covers all four:

$$P = \text{sx}(a) \cdot \text{sx}(b), \qquad \text{MUL} = P[31{:}0], \qquad \text{MULH, MULHSU, MULHU} = P[63{:}32]$$

$P$ fits in 66 bits, but only bits 63:0 are used, and two's-complement addition modulo $2^{64}$ is
exact for them, so every internal vector is sign-extended or truncated to 64 bits.

**Radix-4 Booth.** Write $y = \text{sx}(b)$ as a 34-bit two's-complement number with $y_{-1} = 0$:

$$y = \sum_{i=0}^{16} d_i \, 4^i, \qquad d_i = -2y_{2i+1} + y_{2i} + y_{2i-1} \in \{-2, -1, 0, 1, 2\}$$

so $P = \sum d_i \, x \, 4^i$ with $x = \text{sx}(a)$: 17 partial products instead of 33, each one
of $\{0, \pm x, \pm 2x\}$, which is a shift and a conditional invert with no adder. A negative
term is formed as $\bar m + 1$; the "+1"s of all negative digits are collected into one extra
vector, giving 18 vectors.

**Carry-save reduction.** A 3:2 compressor takes three vectors and returns two,

$$s = u \oplus v \oplus w, \qquad c = \text{maj}(u, v, w) \ll 1, \qquad s + c = u + v + w \pmod{2^{64}}$$

with one full-adder delay and no carry chain. The number of vectors falls by a factor of 1.5 per
layer, so 18 vectors take six layers: $18 \to 12 \to 8 \to 6 \to 4 \to 3 \to 2$. EX now holds
about 3 gate levels of Booth select plus 6 full adders (about 12 levels), and registers the two
vectors $S$ and $C$ with $S + C = P$.

**MEM does the long add.** $P = S + C$ is a 64-bit carry-propagate adder, the only part of a
multiply with a long carry chain, and it moves to MEM, where a multiply had nothing else to do.
$S$ travels in the EX/MEM `result` and `addr` fields (unused by a multiply), $C$ in one new 64-bit
field. The selected half goes through the same mux as load data.

**Latency.** The full product exists at the end of MEM, like load data, so a consumer directly
behind MULH/MULHSU/MULHU waits one cycle. MUL's low word is different: the low 32 bits of $S + C$
need only a 32-bit add of two flop outputs, which is forwarded to the next instruction (variant C2).
The 64-bit add is not forwarded, because that would put it back in front of EX's forwarding mux.

| Variant (CoreMark, 10 iterations) | `-O2` | v2 flags |
|---|---|---|
| v2, single-cycle multiply | 2.710 | 3.145 |
| v2.1 C1, load-latency multiply (with late branches) | 2.824 | 3.295 |
| **v2.1 C2, MUL low word forwarded (shipped)** | **2.901** | 3.295 |

With the v2 flags the compiler schedules multiplies away from their consumers, so the latency
costs nothing; at `-O2` it cost about 3 %, which C2 recovers. Post-global-route STA put C2's
register-to-register slack at 4.14 ns against 3.93 ns for C1, so the 32-bit add is off the critical
path and C2 ships. Booth halves the partial products and carry-save avoids a second full adder:
core synthesis area fell from 214 k to 207 k µm² at that step (212 k µm² shipped, with late
branches and C2).

**Verification.** `test_mul`: all four ops against Python big integers, corner operands (0, ±1,
INT_MIN, all ones, alternating bits) and random pairs, checking $S + C \bmod 2^{64}$. A bit-exact
Python model of the tree proved which carry-save bits are constant zero (they are toggle
exclusions with that reasoning), over all ops, 100 corner pairs and 30 000 random pairs.

## Divider

Restoring division on magnitudes, one quotient bit per cycle:

```
for i in 31..0:  R <- (R << 1) | Q[31];  Q <- Q << 1
                 if R >= D:  R <- R - D;  Q[0] <- 1
q = (sa xor sb) and b != 0 ? -|q| : |q|        r = sa ? -|r| : |r|
```

32 iterations plus setup and result: **34 cycles**. The RISC-V special cases fall out of the
algorithm with no extra logic. Divide by zero: every trial subtraction succeeds, so
$q = \text{0xFFFF\_FFFF}$ and $r = a$, exactly what the spec mandates. $-2^{31} \div -1$:
$|q| = 2^{31}$, the sign fix leaves `0x8000_0000` and $r = 0$, again the mandated result.

![Divider state machine (multiply is pipelined and has no FSM).](../../figures/fsm_mdu.svg){.half}

The divider is the slowest thing left in the core. Dhrystone, which divides, spends about 7 % of
its cycles there; radix-4 SRT would roughly halve that. `test_mdu`: all divide ops × corner values
(÷0, overflow, ±1) plus random ops, back-to-back issue and kill-in-flight.

## CSRs, traps and interrupts

Machine mode only: `mstatus` (MIE, MPIE; MPP fixed at 11), `misa`, `mie`, `mip` (wired to the
MSIP/MTIP/MEIP inputs), `mtvec` (direct or vectored), `mscratch`, `mepc`, `mcause`, `mtval`,
`mcycle[h]`, `minstret[h]`, the user aliases `cycle/time/instret`, the ID registers, and the debug
CSRs `dcsr`/`dpc`. Unknown addresses and writes to read-only CSRs are illegal.

```
pending = mip & mie        take_irq = mstatus.MIE and |pending
mret:   MIE <- MPIE, MPIE <- 1, pc <- mepc
```

`minstret` counts on WB retirement, which is what the ISS counts. The `time` CSR reads the
timer's `mtime` directly, so `rdtime` and the memory-mapped counter always agree. WFI stops the
core clock until an enabled interrupt is pending (next chapter).

# Clock gating and WFI sleep {#cg}

![The 86 integrated clock gates and what each one gates.](../../figures/clock_gating.svg){.full}

**Why.** A flip-flop's clock pin draws energy on every edge, whether or not D differs from Q. With
Sky130 HD typical-corner Liberty data each `dfxtp_1` costs about 46.1 fJ per cycle at its CLK pin
(40.3 fJ internal plus 5.8 fJ of $CV^2$). v1 clocked all 4 413 core flops every cycle, a floor of
$4413 \times 46.1\,\text{fJ} = 203\,\mu\text{W/MHz}$ before any logic toggled. Most of that state is
written rarely:

| Group | Flops | Written when | Clock duty (CoreMark) |
|---|---|---|---|
| register file x1..x31 | 992 | WB writes that word | 2.1 % |
| BTB, 32 entries | 1 824 | a taken branch updates that entry | 0.2 % |
| BHT, 16 rows × 16 counters | 512 | a branch resolves into that row | 1.0 % |
| RAS, 4 entries | 120 | a call commits to that slot | 0.1 % |
| divider datapath | 137 | a divide runs | ~0 % |
| CSR configuration | 160 | trap entry or CSR write | 0 % |

**How.** `gclk = clk ∧ en_l`, where `en_l` is the enable latched while `clk` is low. The enable
comes from logic clocked by the previous rising edge and may glitch during the high phase, but
the latch is closed then, so `gclk` can only rise with `clk` and only for a full high phase. On
Sky130 this is the library cell `sky130_fd_sc_hd__dlclkp_1`, so CTS and STA see a real clock gate
and check setup and hold on its GATE pin. Simulation uses a behavioural latch with the same
function; the FPGA build sets `gclk = clk` and keeps an enable on every register, because FPGA
clocks must stay on the global network.

**Granularity is a calculation.** An ICG costs about 39.5 fJ per cycle at its own CLK pin. Gating
a group of $n$ flops with duty $\delta$ saves $n \cdot 46.1\,(1 - \delta)$ fJ per cycle and costs
39.5 fJ. Per-counter gates on the 2-flop BHT counters would cost more than they save, which is
why the BHT is gated per row of 16 counters.

**WFI sleep.** WFI sets `sleep_q`; any pending enabled interrupt clears it. The whole core then
runs on `clk` gated by `!sleep_q || irq_wake || rst`; only `sleep_q` and that one gate see the
free clock. A pending debug halt request also opens it. The demo arms the timer and executes
WFI: `mtime` advances 2 963 ticks while `mcycle` advances 6, which shows the core clock really
stops.

| Result (v2 core, Sky130 HD, synthesis) | Gated | Same RTL, ungated | v1 |
|---|---|---|---|
| Cells | 23 821 | 28 111 | 25 060 |
| Area (µm²) | 210 368 | 239 176 | 237 461 |
| Clock-pin energy, CoreMark (µW/MHz) | **39.0** | 206.9 | 203.4 |

Gating removed 4 290 per-flop enable muxes for 86 ICGs: 12 % less area than the ungated build of
the same RTL and **−81 % clock-pin energy**, with identical cycle counts. In WFI sleep the model
gives about 0.09 µW/MHz. (The final v2 core with debug measures 40.9 µW/MHz, the figure in the
comparison tables.)

**What this number is not.** It counts only leaf CLK pins, with exact per-ICG pulse counts from
simulation and exact flop counts per gated net from the mapped netlist. It leaves out the clock
tree and all datapath toggling. It is a lower bound for comparing two cores, not a power figure,
and it has not been re-run on v2.1. The cost shows up in layout: the routed v2.1 core has a worst
setup clock skew of 2.13 ns at tt, against 0.45 ns for the ungated v1 (chapter
[Physical design](#physical)).
