# Verification {#verif}

![Verification flow: Python models first, then cocotb unit tests, ISA tests with trace comparison, system tests, merged coverage.](../../figures/verification_flow.svg){.full}

## Principle: a model first, then the RTL is checked against it

| Level | Golden reference | Comparison |
|---|---|---|
| Instruction | `model/iss.py`: RV32IM + Zba/Zbb + Zicsr, machine-mode traps | retirement trace, instruction by instruction |
| Block | `model/*.py`: ALU, multiplier, divider, BMU, predictor, caches, UART, I²C, PWM, WDT, DMA, accelerator, JTAG | cocotb, cycle- or transaction-level |
| System | CoreMark CRCs, self-checking firmware, OpenOCD + GDB | console output and exit code |

The models were written before the RTL, from the specifications (ISA manual, privileged spec,
debug spec, I²C UM10204, memory map), so a misunderstanding in the RTL shows up as a mismatch and
not as a shared bug. Where a model was wrong, the RTL found it (the ISS accepting reserved FENCE
encodings).

**Retirement trace.** With `+trace` the RTL writes one line per instruction retired in WB (PC,
instruction, destination register, value, CSR reads, traps); the ISS writes the same format and
`trace_compare.py` reports the first difference. This catches errors a self-checking test misses,
such as a wrong value written to a register the test never reads back.

## Test inventory and results (v2.1)

| Suite | Count | Result |
|---|---|---|
| riscv-tests rv32ui, rv32um, Zba, Zbb + CSR/trap test + late-branch test, ASIC build | 72 | 72/72 pass, every trace matches the ISS |
| the same on the FPGA build (`ONION_NO_CG`: LUT-RAM register file and predictor) | 72 | 72/72 |
| cocotb unit-test suites | 22 suites, 44 tests | 22/22 pass |
| system: demo, UART boot, v2 peripherals with FIR variants A to D, JTAG debug (45 checks), toggle firmware, profiling-log run, CoreMark, Dhrystone | 7 coverage runs | all pass, on both builds |

| Unit suite | DUT | Tests |
|---|---|---|
| test_alu, test_bmu, test_mul, test_mdu, test_regfile, test_decoder | core units | 2, 1, 1, 2, 1, 2 |
| test_bpred | branch predictor with RAS | 1 |
| test_icache, test_dcache | caches against a burst AXI memory model | 3, 2 |
| test_xbar | interconnect | 1 |
| test_uart, test_gpio, test_timer, test_spi, test_intc, test_fifo | v1 peripherals | 3, 1, 1, 1, 1, 1 |
| test_i2c, test_pwm, test_wdt, test_dma | v2 peripherals | 3, 3, 2, 3 |
| test_jtag_dtm | JTAG TAP and DTM | 6 |
| test_accel | MAC accelerator | 3 |

**The late-branch test** (`sw/tests/onion/late_branch.S`, trace-compared like the riscv-tests):
all six conditions taken and not taken with signed and unsigned edge values; the loaded operand in
rs1, rs2 and both; byte and half loads; one instruction of every class behind the branch (ALU,
load, store, multiply, CSR, JAL, JALR, branch, divide, ECALL); a loop whose branch alternates so it
mispredicts both ways with a store on the fall-through path; a misaligned load behind a taken and
a not-taken late branch (trap count 0 and 1); and a feeding load that misses in the D-cache.

**Constrained-random techniques.** Conflict-heavy addresses for the caches (few tags × few
indices, so evictions and dirty write-backs happen constantly); random AXI back-pressure and
latency; random asynchronous events (FENCE.I during a refill, divider kill, TAP reset mid-scan);
extreme operands (±2³¹, ÷0, −2³¹/−1, ±32767 / −32768 into the accelerator); mutation checks on the
PWM and DMA models to prove the tests can fail.

## Coverage

All Verilator models are built with line and toggle coverage. `coverage_report.py` merges every
unit, ISA and system run by RTL source point (not by instance path): 101 files in v2.1 (22 unit,
7 system, 72 riscv-tests).

| | v1 | v2 | v2.1 |
|---|---|---|---|
| Line + branch | 97.9 % | 90.7 % | **98.1 %** (1 213 / 1 237) |
| Toggle, raw | 91.0 % | 81.6 % | **90.1 %** (15 300 / 16 985) |
| Toggle, with documented exclusions | 99.1 % | 87.2 % | **97.8 %** (15 300 / 15 642) |

**Why v2 fell and how v2.1 recovered.** v2 added I²C, PWM, watchdog, DMA, the scratchpad and the
whole debug path, but most of their tests ran only on the normal simulator. The JTAG test drives
the SoC through a socket and had never run with coverage, so the debug module read 23 % line
coverage: unknown, not 23 %. v2.1 runs the JTAG test on the coverage build, added debug checks,
a toggle firmware (peripheral register sweeps, watchdog counter from its maximum, PWM prescaler
through all 16 bits, the DMA error path on both channels, writes while busy, unused register
offsets, the accelerator's ReLU clamp) and a profiling-log run.

**Exclusions.** Only bits that never toggled are ever excluded, and each rule in
`scripts/toggle_exclusions.py` states why the bits are constant by construction: slave address bits
outside a slave's window, byte-offset bits of word addresses, PC bits 1:0 without the C extension,
upper PC bits of committed instructions (only ever in ROM or SRAM), AXI burst-length bits 7:4 (no
master issues more than 16 beats), WARL bits of `mie`/`mip`, the I-cache master's tied-off write
channel, and the Booth "+1" vector and carry-save bits that are zero by construction (proved with
a bit-exact model of the tree).

| RTL file (lowest toggle) | Line | Toggle raw | Toggle excl. |
|---|---|---|---|
| `periph/i2c.sv` | 98.6 % | 72.9 % | 91.9 % |
| `bus/axil_reg_bridge.sv` | 96.2 % | 79.7 % | 91.8 % |
| `periph/uart.sv` | 97.8 % | 69.4 % | 93.1 % |
| `bus/axil_xbar.sv` | 100.0 % | 85.8 % | 94.6 % |
| `periph/timer.sv` | 100.0 % | 88.9 % | 95.9 % |
| `top/soc_top.sv` | 100.0 % | 85.2 % | 95.9 % |

**What is still not covered, and why.** 24 line points. Most are FSM `default:` arms and
clock-gate conditions that are constant in one build (unreachable by design), the `$readmemh`
plus-arg branches of the boot ROM, and three debug-module lines that need a DMI access *while* a
system-bus access is in flight (`sbbusyerror`). The JTAG test cannot time that: one DMI scan is
about 45 TCK, an SBA access finishes in a few system clocks. Two `mac_accel.sv` lines (the ReLU
clamp) are exercised and checked but never counted by Verilator; v1 shows the same two lines.
The remaining untoggled bits are mostly in the bus fabric and are left visible rather than excluded
without a proof, which is why toggle coverage stays below v1.

# Physical design {#physical}

## Flow

| Step | Tool | Setting |
|---|---|---|
| Synthesis | Yosys (in LibreLane 3.0.17) | `-DSKY130`: clock gates as `sky130_fd_sc_hd__dlclkp_1` |
| Floorplan | OpenROAD | core utilisation 30 %, die 1 007 × 1 018 µm |
| Placement | OpenROAD (RePlAce, detailed placement) | target density 40 % |
| CTS | TritonCTS | 86 gated clock nets |
| Timing repair | OpenROAD resizer | setup and hold, after CTS and after global route |
| Routing | FastRoute, TritonRoute | 0 violations after 59 detailed-route iterations |
| Extraction, STA | OpenRCX, OpenSTA | 9 corners: {ss, tt, ff} × {min, nom, max} parasitics |
| Sign-off checks | Magic, KLayout, Netgen | DRC, LVS, antenna, XOR |

Constraints: the same SDC as v1's headline run (`core_v2.sdc`: 0.25 ns clock uncertainty,
input and output delays of 30 % of the period on every port, except 0.5 / 0.8 ns output delay on
the I-cache and D-cache next-address ports, and false paths on unconnected address bits). The runs used 8- to 16-vCPU cloud servers; one core run takes about 2.5 hours, dominated by
single-threaded post-CTS timing repair.

## Timing per corner

| Process corner | Extraction | Reg-to-reg setup WNS (10 ns) | Fmax |
|---|---|---|---|
| tt 25 °C 1.80 V | nominal | −1.119 ns | **89.9 MHz** |
| tt | min | −0.146 ns | 98.6 MHz |
| tt | max | −1.853 ns | 84.4 MHz |
| ss 100 °C 1.60 V | nominal | −11.179 ns | **47.2 MHz** |
| ss | max | −12.262 ns | 44.9 MHz |
| ff −40 °C 1.95 V | nominal | +3.691 ns | 158.5 MHz |

Table: Register-to-register hold slack is positive at every corner (worst +0.111 ns, ff). The
headline numbers use the nominal extraction corner, as v1's did.

| Like-for-like comparison with v1 | v1 | v2.1 | Change |
|---|---|---|---|
| tt reg-to-reg, own best run | 87.1 MHz (12.5 ns run) | 89.9 MHz (10 ns run) | +3 % |
| tt reg-to-reg, both at 10 ns | 86.9 MHz | 89.9 MHz | +3 % |
| ss | 46 MHz | 47.2 MHz | +3 % |
| tt, all paths | 84.8 MHz (flop → I-cache address) | 81.6 MHz (debug port → debug port) | −4 % |

**Why the routed gain is smaller than the estimate.** Before detailed routing, the quick timing
runs (post-global-route STA at a 12.5 ns target, tt) compared the core variants:

| Variant | Reg-to-reg slack | Critical path | Std-cell area |
|---|---|---|---|
| v2 | 2.80 ns | 9.70 ns | 530 394 µm² |
| v2.1 steps 1–2 | 3.13 ns | 9.37 ns | 538 876 µm² |
| v2.1 steps 1–4 (split multiplier, late branches) | 3.93 ns | 8.57 ns | 481 472 µm² |
| + MUL low word forwarded (shipped) | 4.14 ns | 8.36 ns | 498 891 µm² |
| + unregistered EX redirect (candidate) | 5.15 ns | 7.35 ns | 486 590 µm² |

The split multiplier removed the deepest path (−14 %). After detailed routing the shipped core's
critical path is 11.12 ns at tt. Three things account for the gap, the first two measured and the
third an inference: detailed-route parasitics are larger than the global-route estimate; the lower
placement density (needed for routing to converge) lengthens wires (2.58 m against v1's 1.90 m);
and the worst setup clock skew is 2.13 ns at tt against v1's 0.45 ns, most likely from balancing 86
gated clock trees. The skew finding is the most promising lead for v2.2: a CTS run with
gate-aware balancing, or coarser gating of the always-busy groups, should be measured before any
more RTL work on Fmax.

**The debug-port path.** The worst tt path overall (WNS −2.252 ns, 81.6 MHz) runs from a debug
register-port input of the core to a debug register-port output. Timed alone, the core gives
those ports generic I/O delays with no flop on either side: 30 % input delay plus 30 % output
delay leave 4 ns of a 10 ns cycle for a purely combinational path. In the SoC they end in
debug-module flops. It disappears with realistic port constraints or a registered port, but that is not
demonstrated until the SoC is laid out.

## Electrical checks

| | tt | ss | ff |
|---|---|---|---|
| Max-slew violations | 1 738 | 15 383 | 66 |
| Max-capacitance violations | 38 | 437 | 3 |
| Max-fanout violations | 0 | 0 | 0 |
| Hold violations (all on debug-port paths) | 2 | 24 | 0 |

v1's routed core had 150 slew violations at tt and 11 341 at ss. Worst IR drop is 10.8 mV (0.6 %
of 1.8 V). The vectorless power estimate at 100 MHz with default activity is 244 mW (internal
79 mW, switching 165 mW, leakage below 1 µW); it does not model clock-gate activity and is not a
power result.

## FPGA

Yosys `synth_xilinx` for Artix-7, whole SoC: 11 344 logic LUTs, 789 LUT-RAM cells, 5 030 flops,
49 BRAM tiles, 8 DSP48, about 12.1 k LUTs including LUT-RAM, inside the 15 k target with room for
the v2.2 blocks. No Vivado place-and-route and no timing on the FPGA yet.

# Reproducing, and what comes next {#next}

## Reproducing the numbers

```sh
scripts/fetch_third_party.sh                  # riscv-tests and CoreMark at pinned commits
make -C sw/bootrom && make -C tb/verilator
make -C sw/bench/coremark                     # OPT=-O2 MARCH=rv32im_zicsr for v1's build
tb/verilator/obj_dir/Vsoc_top +sram=sw/bench/coremark/build/coremark.hex +uart_div=4 +max_cycles=400000000
make -C sw/tests && python3 scripts/run_isa_tests.py
python3 scripts/run_system_tests.py           # demo, peripherals, JTAG, CoreMark, Dhrystone
(cd tb/cocotb && python3 run_all.py)          # unit tests
sh syn/area_sky130.sh && sh syn/soc_xc7.sh    # core area, Artix-7 SoC
make -C tb/verilator COVERAGE=1 && (cd tb/cocotb && python3 run_all.py) && \
  SIM_OBJ=obj_dir_cov python3 scripts/run_isa_tests.py && \
  SIM_OBJ=obj_dir_cov python3 scripts/run_system_tests.py && python3 scripts/coverage_report.py
```

For v1, check out `20616f2` and run the same commands (copy `syn/area_sky130.sh` and
`syn/soc_xc7.sh` over with the v1 core file list). Tools: Verilator 5.020, GCC 13.2, Yosys 0.33,
cocotb 1.9.2, LibreLane 3.0.17. The layout flow and its results are in `syn/openlane/`. This
report builds with `node docs/report/v2.1/make_pdf.js`.

## Still open at the time of writing

* The 12.5 ns layout run of the shipped core (v1's target, the cleanest like-for-like comparison).
* The full layout of the unregistered-redirect candidate (CoreMark 3.433). It ships only if
  Fmax × IPC beats the registered core.

## Roadmap

| Version | Scope |
|---|---|
| **v2.2**, "a real MCU" | priority interrupt controller with nesting; sleep and stop modes with wake-up sources; memory protection unit; DSP/SIMD instructions; plus the open items above: clock-skew analysis, a registered debug port, an FPGA bitstream on a board |
| **v3** | a ground-up rewrite with one novelty (for example compute-near-cache or custom machine-learning instructions) |
| not planned | flash controller, analog, USB, floating point |

# Appendix: all state machines {#appendix}

![The main state machines of the SoC and the handshakes between them.](../../figures/fsm_all.svg){.full}

![UART transmitter.](../../figures/fsm_uart_tx.svg){.half}

![SPI master.](../../figures/fsm_spi.svg){.half}
