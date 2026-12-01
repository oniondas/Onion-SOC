# Verification plan and methodology

## 1. Principle: a model first, then the RTL is checked against it

![verification flow](../figures/verification_flow.svg)

| Level | Golden reference | Comparison | Where |
|---|---|---|---|
| Instruction | `model/iss.py` (architectural RV32IM + Zicsr + M-mode traps) | retirement trace, line by line | `scripts/run_isa_tests.py`, `scripts/trace_compare.py` |
| Block | `model/rv32.py`, `bpred_model.py`, `cache_model.py`, `accel_model.py`, `uart_model.py` | cocotb, cycle- or transaction-level | `tb/cocotb/test_*.py` |
| System | CoreMark CRCs, self-checking firmware | console output + EXIT code | `scripts/run_system_tests.py` |

The models were written **before** the RTL from the specification (ISA manual, privileged spec,
memory_map.md), so a misunderstanding in the RTL shows up as a mismatch, not as a shared bug.
Where the models themselves were wrong, the RTL found it. Example: the decoder sweep caught the ISS
accepting reserved FENCE encodings.

## 2. Retirement trace

With `+trace=<file>` the RTL writes one line per instruction retired in WB:
```
<pc> <instr> <rd> <value>        (rd = 00 / value = 0 when the instruction writes no register)
```
The ISS writes the same format. Stores are not in the trace; they are checked through the
loads and self-checks that read the memory back, and through the cache tests, which compare the
whole AXI write log against the model. `trace_compare.py` reports the first differing line with 3 lines of
context. Up to 4 trailing lines are tolerated, because the RTL keeps retiring instructions for 4
cycles after the EXIT store. This catches errors that a self-checking test would miss, e.g. a wrong
value written to a register the test never reads back.

## 3. Test inventory

* **riscv-tests** rv32ui (41) + rv32um (8): upstream test bodies, own environment header
  (`sw/tests/env/riscv_test.h`). `ma_data` is excluded (misaligned accesses trap in v1).
* **`onion-csr_all`** (`sw/tests/onion/csr_all.S`): every CSR, WARL masks (mepc, mtvec, mie,
  misa, mip), read-only/unknown CSR → illegal with mtval = instruction, unknown SYSTEM word, ECALL/EBREAK,
  misaligned jump target, fetch from non-cacheable space, MRET MIE/MPIE semantics, simctrl PUTC. Self-checking *and* trace-compared.
* **cocotb unit tests**: 15 files, 24 tests (list and checks in REPORT.md §5.2). Random tests use
  fixed seeds, so they are reproducible.
* **System**: `sw/demo` (self-checking, prints PASS/FAIL per feature), UART boot (the whole demo
  image goes through the boot ROM loader at 115200 Bd), CoreMark, Dhrystone.

## 4. Constrained-random techniques used

* Conflict-heavy address generation for the caches: few tags × few indices, so evictions, dirty
  write-backs and same-line store→load sequences happen constantly.
* Random AXI backpressure (R/B ready, AR/AW latency) in the cache and interconnect tests.
* Random asynchronous events: FENCE.I during an I-cache refill, MDU `kill` mid-operation.
* Extreme operands: ±2³¹, ÷0, −2³¹/−1, ±32767/−32768 accelerator inputs to force saturation.

## 5. Coverage

All Verilator models are built with `--coverage-line --coverage-toggle`.
`scripts/coverage_report.py` merges every unit, ISA and system run by RTL source point (not by
instance path), so one RTL statement is a single point whether a unit test or the SoC
exercised it. Results and the list of uncovered lines: REPORT.md §6.
`sw/cov/toggle.c` is a system test written for toggle coverage. It drives counter upper bits,
every configuration register, the far address space and far PCs 0 → 1 → 0, and checks the
read-back values. Bits that are constant by construction are excluded only through the documented
rules in `scripts/toggle_exclusions.py`. The report shows both the raw and the excluded figure.

## 6. Static checks

* Verilator `--lint-only -Wall`: clean. The only waivers are per-signal `UNUSED` waivers in
  `rtl/lint.vlt`, e.g. the address bits that a slave ignores.
* Yosys: no latches inferred (`syn/synth_generic.ys`).
* Every flop is reset synchronously or is a deliberately un-reset datapath or RAM register
  (architecture.md §3).
