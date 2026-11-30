# Core sub-units — `decoder`, `regfile`, `alu`, `mdu`, `csr`

Files: `rtl/core/{decoder,regfile,alu,mdu,csr,onion_pkg}.sv`.
Golden model: `model/rv32.py` (ALU/MDU functions) and `model/iss.py` (decode, CSR, traps).

---

## 1. `decoder` — RV32IM + Zicsr + Zifencei

**What.** Purely combinational: 32-bit instruction → one `onion_pkg::ctrl_t` bundle
(ALU op, operand sources, immediate, MDU/CSR op, load/store size, branch type, `uses_rs1/rs2`,
`rf_we`, `illegal`, `is_ecall/ebreak/mret/fencei`). WFI decodes as a legal no-op.

**Immediates** (ISA Fig. 2.4). Bit 31 of the instruction is always the sign bit, so sign extension
is a fan-out of one wire, never a mux:

```
I: {20{i31}, i[31:20]}                      S: {20{i31}, i[31:25], i[11:7]}
B: {19{i31}, i31, i7, i[30:25], i[11:8], 0}  U: {i[31:12], 12'b0}
J: {11{i31}, i31, i[19:12], i20, i[30:21], 0}
```

**Why one bundle.** The pipeline register `id_ex_t` carries the bundle unchanged, so a new
instruction only touches the decoder. `rf_we` is cleared when `rd = x0`, so no stage ever needs an
`rd ≠ 0` test for writes (the forwarding unit still checks it for safety).

**Illegal detection.** Every field combination outside the ISA tables (reserved funct3/funct7,
FENCE with funct3 ∉ {0,1}, any SYSTEM/PRIV word other than the exact ECALL/EBREAK/MRET/WFI encodings) sets `illegal`.
The CSR file adds "write to a read-only CSR" and "unknown CSR". EX turns either into mcause = 2 with
mtval = instruction bits.

**Verification.** `test_decoder` (via `tb/cocotb/wrappers/decoder_wrap.sv`, which flattens the struct)
sweeps all 128 opcodes × 8 funct3 × 5 funct7 values and checks the legal/illegal decision against
the ISS, then checks the immediates and register fields of 5000 random legal instructions. That sweep found a real ISS bug (reserved FENCE funct3 accepted),
fixed in the model.

---

## 2. `regfile` — 32 × 32, 2R1W, write-through

* Asynchronous read → maps to **distributed LUT-RAM** (RAM32M) on 7-series: 2 read ports × 32 bits
  ≈ 12 RAM32M ≈ 48 LUTs, versus 1024 FFs + two 32:1 muxes (≈ 700 LUTs) for a flop array.
* **Write-through**: `rd = (we ∧ wa = ra) ? wd : mem[ra]`. That closes the distance-3 RAW hazard
  (producer in WB, consumer in ID) without a WB→ID forwarding path. See core.md §2.
* x0: the read is masked (`ra = 0 → 0`) and the write is suppressed, so x0 never holds a value even
  in simulation.

`test_regfile`: 5000 random cycles of writes and dual reads against a Python array, including
same-cycle write/read of the same register (write-through) and x0 writes.

---

## 3. `alu` — shared adder, one shifter

![alu and mdu datapaths](../figures/alu_mdu.svg)

```
sum  = {0,a} + {0, sub ? ~b : b} + sub             (33-bit; sub for SUB, SLT, SLTU)
SLTU = ¬sum[32]                                     (carry-out 0 ⇔ borrow ⇔ a < b unsigned)
SLT  = (a[31] ≠ b[31]) ? a[31] : sum[31]            (signs differ: the negative one is smaller)
SRL/SRA = $signed({fill, a}) >>> b[4:0],  fill = SRA ∧ a[31]
SLL  = rev( SRL(rev(a)) )                           (bit reversal is free wiring)
```

**Why.** One adder serves 4 operations (saves ≈ 2 × 32 LUTs of comparators), and the bit-reversal
trick makes SLL reuse the right shifter (a second 32 × 5 barrel shifter is ≈ 100 LUTs). The cost
is one extra 2:1 mux level in front of and behind the shifter, which is not on the critical path
(that is the cache-to-PC path, see core.md §5).

`test_alu`: all ops × 11 × 11 corner values (0, 1, 2, 31, 32, 0x7FFF_FFFF, 0x8000_0000, …) + 20 000 random vectors against `model/rv32.py:alu`.

---

## 4. `mdu` — RV32M, multi-cycle

![mdu FSM](../figures/fsm_mdu.svg)

**Multiply.** Both operands are extended to 33 bits with their sign bit (signed operand) or 0
(unsigned operand). A single signed 33 × 33 multiply then covers all four variants:

```
P = sx(a) · sx(b)   (66 bits)       MUL = P[31:0]     MULH/MULHSU/MULHU = P[63:32]
```
The product is registered (2 EX cycles = 1 stall). On Artix-7 Yosys maps it to 4 DSP48E1.

**Divide.** Restoring division on magnitudes, one quotient bit per cycle:
```
for i in 31..0:  R ← (R << 1) | Q[31];  Q ← Q << 1
                 if R ≥ D:  R ← R − D;  Q[0] ← 1
q = (sa ⊕ sb ∧ b≠0) ? −|q| : |q|        r = sa ? −|r| : |r|
```
32 iterations + setup + result = **34 cycles**.

The RISC-V special cases fall out of the algorithm with no extra logic:
* ÷0: every trial subtraction succeeds, so q = 0xFFFF_FFFF and r = a. The spec mandates exactly this.
* −2³¹ ÷ −1: |q| = 2³¹, the sign fix leaves 0x8000_0000, and r = 0. Again the mandated result.

`model/rv32.py:iterative_div` is a bit-level copy of the algorithm and was checked against the
reference definition on 80 000 vectors before the RTL was written.

**Handshake.** `req` is held while EX holds the instruction; `done` stays high until `ack` (EX
advances) or `kill` (trap/flush). The core re-captures the operands while it is held (see core.md §2,
"operand refresh"), so the MDU always starts with forwarded values.

**Why not a single-cycle multiplier or a faster divider?** A 32 × 32 multiply in the EX critical
path would cost Fmax. The extra MUL cycle costs ≈ 0.03 CPI on CoreMark. Division is rare in CoreMark
but takes 7 % of Dhrystone cycles; radix-4 SRT would halve that (v2 roadmap).

`test_mdu`: all 8 ops × 11 corner values (÷0, overflow, ±1, 0x8000_0000, …) + 3000 random ops,
back-to-back issue, and a kill-in-flight test, all compared to `model/rv32.py:mdu`, plus a latency
check (MUL = 2, DIV = 34).

---

## 5. `csr` — machine-mode CSRs, traps, interrupts

![trap state machine](../figures/fsm_trap.svg)

Implemented CSRs: `mstatus` (MIE, MPIE; MPP hard-wired to 11), `misa` (RV32IM), `mie`, `mip`
(read-only, wired to the MSIP/MTIP/MEIP inputs), `mtvec` (direct or vectored), `mscratch`, `mepc`,
`mcause`, `mtval`, `mcycle[h]`, `minstret[h]`, and the user read-only aliases `cycle`, `time`,
`instret` (+h). Also `mvendorid`, `marchid`, `mimpid` = 1, `mhartid` = 0.
Unknown addresses or writes to the read-only space (`addr[11:10] = 11`) are illegal.

```
pending  = mip ∧ mie                  take_irq = mstatus.MIE ∧ |pending
priority = MEI(11) > MSI(3) > MTI(7)   (privileged spec §3.1.9)
trap:  mepc ← pc, mcause ← {irq, cause}, mtval ← tval, MPIE ← MIE, MIE ← 0
       pc ← mtvec.BASE + (vectored ∧ irq ? 4·cause : 0)
mret:  MIE ← MPIE, MPIE ← 1, pc ← mepc
```

**Why in EX.** EX is the commit point (core.md §4), so a CSR read sees every older instruction's
effects and no CSR hazard logic is needed. `minstret` counts on WB retirement, which is what the
ISS counts. The read-only `time` CSR reads the timer's `mtime` directly, so `rdtime` and the
memory-mapped `mtime` always agree.

Verification is at system level: the rv32ui `csr`/`scall`/`sbreak`/`illegal`/`ma_fetch` tests,
interrupts in `sw/demo` (MTI × 3, MEI via INTC, MSI), and the per-instruction trace comparison with
the ISS, which also compares the trap PC and every CSR read value.
