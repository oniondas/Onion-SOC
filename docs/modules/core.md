# `core` — RV32IM 5-stage pipeline

File: `rtl/core/core.sv` (uses `decoder`, `regfile`, `alu`, `mdu`, `csr`, `bpred`).

## 1. What and why

A classic in-order 5-stage pipeline (IF, ID, EX, MEM, WB). It was chosen over a 3-stage
design (higher CPI pressure on Fmax) and over a superscalar design (area, verification effort)
because 5 stages is the sweet spot for 100 MHz on Artix-7 with CPI close to 1.

| Stage | Work | Pipeline register |
|---|---|---|
| IF  | PC, BHT/BTB lookup, I-cache tag compare (RAM read happened at the previous edge) | `d_q` (`if_id_t`) |
| ID  | decode, register read (write-through), load-use detection | `e_q` (`id_ex_t`) |
| EX  | forwarding, ALU, branch resolution, MDU, CSR, exception/interrupt **commit point**, D-cache index | `m_q` (`ex_mem_t`) |
| MEM | D-cache hit/store, uncached access, load alignment, FENCE.I | `w_q` (`mem_wb_t`) |
| WB  | register write, retirement trace | — |

## 2. Hazards — the maths of the stall conditions

Let `P` = producer, `C` = consumer, and let *d* be the distance in stages between them.

**RAW through forwarding.** ALU results exist at the end of EX. With two forwarding sources
into EX (from the MEM register and from the WB register) every distance *d* ≥ 1 is covered:

```
fwd_a = (MEM.rf_we ∧ MEM.rd = rs1 ∧ ¬MEM.is_load) ? MEM.result
      : (WB.rf_we  ∧ WB.rd  = rs1)               ? WB.data
      :  ID/EX.rs1_val                        (x0 forced to 0)
```
MEM has priority because it is the *younger* producer. Distance 3 (producer in WB while the
consumer is in ID) is covered by the register file's write-through bypass.

**Load-use.** Load data exists only at the end of MEM, i.e. one stage later than ALU results:
```
ld_use = ID.valid ∧ EX.valid ∧ EX.is_load ∧ EX.rd ≠ 0 ∧ (ID.uses_rs1 ∧ ID.rs1 = EX.rd ∨ ID.uses_rs2 ∧ ID.rs2 = EX.rd)
```
→ hold IF/ID, inject one bubble into EX; the load then forwards from WB. Cost = 1 cycle per
dependent load (CoreMark: 0.065 cycles/instruction).

**Operand refresh while EX is held.** When EX is frozen (multi-cycle MDU or D-cache stall),
the producers in MEM/WB keep moving, so a value forwarded *this* cycle could disappear next cycle.
The EX register therefore re-captures `fwd_a/fwd_b` every held cycle. This is the subtle bug that
most first-time pipelines have; it is covered by riscv-tests (mul/div after loads) and CoreMark.

**Control.** Branches/jumps resolve in EX:
```
mispredict = is_ctrl ? (taken ≠ pred_taken) ∨ (taken ∧ target ≠ pred_target)
                     : pred_taken           (BTB alias on a non-branch)
```
→ flush IF and ID (2-cycle penalty) and redirect. Predicted-taken branches that are correct cost 0.

**Structural.** The only shared resource is the AXI-Lite bus (I-cache vs D-cache refills),
arbitrated outside the core.

## 3. Stall / flush priority

```
1. g_stall      (D-cache not ready in MEM)  → freeze all stages, bubble into WB
2. mem_redirect (FENCE.I finished in MEM)  → flush IF/ID/EX, PC ← pc+4, invalidate I-cache
3. ex_redirect  (trap, MRET, mispredict)   → flush IF/ID (+EX for traps)
4. mdu_stall    (MUL/DIV busy in EX)       → hold IF/ID/EX, bubble into MEM
5. ld_use                                  → hold IF/ID, bubble into EX
6. I-cache miss                            → bubble into ID
```

## 4. Precise traps

The **EX stage is the commit point**. Instructions older than EX (in MEM/WB) cannot fault in v1
(misalignment is detected in EX, bus errors are not reported), so killing EX and everything younger
yields precise exceptions without a reorder buffer:

```
take_trap = EX.valid ∧ ¬g_stall ∧ ¬mem_redirect ∧ (exception ∨ (mstatus.MIE ∧ |(mip ∧ mie)))
mepc ← EX.pc, mcause ← {irq, code}, mtval ← tval, MPIE ← MIE, MIE ← 0
PC   ← mtvec.BASE (+ 4·cause for vectored interrupts)
```
Exception priority inside one instruction follows privileged spec Table 3.7: fetch access fault →
illegal → ECALL/EBREAK → misaligned jump target → misaligned load/store.
CSR writes also happen in EX, in program order, so no CSR hazard exists.

## 5. Timing (critical path) and the fix applied

Synthesis + STA (report §7) showed the critical path
`D-cache tag RAM → tag compare → stall → pc_next mux → I-cache RAM address`.
The fix: the I-cache address is driven from **stall-independent** versions of every redirect
decision (`*_u` signals); the architectural PC still holds during a stall. If the D-cache stalls,
the I-cache has read a speculative index, `icache.rd_match` sees the mismatch and the core simply
holds one cycle. Measured CPI cost on CoreMark: < 0.001. Likewise the D-cache `addr_next` no longer
depends on the stall (the D-cache leaves IDLE on any stall and supplies its own RAM address).

## 6. Timing diagram — load-use followed by a mispredicted branch

```
cycle        1    2    3    4    5    6    7    8
lw  x5,0(a0) IF   ID   EX   MEM  WB
add x6,x5,1       IF   ID   ID*  EX   MEM  WB          * load-use hold, bubble into EX
beq x6,..,L            IF   IF   ID   EX   MEM  WB      resolves taken, BTB said not-taken
i+1 (wrong)                      IF   ID   ✗            flushed
i+2 (wrong)                           IF   ✗            flushed
L:                                         IF   ID ...  2-cycle penalty
```

## 7. Trade-offs and what v2 would change

* **No return-address stack**: returns are predicted from the BTB's last target; Dhrystone's
  23.8 % mispredict rate is mostly `ret`. A 4-entry RAS is the cheapest CPI win left (≈ −0.05 CPI).
* **Branch resolution in EX** costs 2 cycles; resolving JAL in ID would save 1 cycle on cold JALs.
* **Iterative divider** (34 cycles): Dhrystone spends 7 % of cycles in DIV stalls; a radix-4
  SRT divider would halve that.

## 8. Verification

* riscv-tests rv32ui (41) + rv32um (8): pass, and the retirement trace matches the Python ISS
  (`model/iss.py`) **instruction by instruction** (`scripts/run_isa_tests.py`).
* CoreMark CRCs (seedcrc 0xe9f5, crclist 0xe714, crcmatrix 0x1fd7, crcstate 0x8e3a) correct.
* Interrupt paths (MTI, MEI via INTC, MSI) checked by `sw/demo`.
