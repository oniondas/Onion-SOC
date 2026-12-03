# OnionSoC v2.1 on the Arty A7-35T with AMD Vivado

The same RTL and the same board wrapper as the open-source build in [`../arty/`](../arty/)
(`rtl/files.f` + `fpga/arty/arty_top.sv` + `fpga/arty/arty.xdc`, `-DSYNTHESIS -DONION_NO_CG`),
built with **AMD Vivado 2026.1** (free Basic tier) instead of Yosys + nextpnr-xilinx, then run on
the same physical board (the public Arty A7-35T "pi3" at [fpgas.online](https://ps1.fpgas.online/fpgas/)).
Nothing in the design was changed for Vivado; only the tool differs.

## Result, side by side

| | openXC7 (Yosys + nextpnr-xilinx) | Vivado 2026.1 | Vivado vs openXC7 |
|---|---|---|---|
| Clock run on the board | 33.33 MHz | **62.50 MHz** | 1.88x |
| Static timing at that clock | PASS (Fmax 34.72 MHz, seed 4) | PASS (WNS +0.021 ns, WHS +0.037 ns) | |
| Post-route Fmax estimate ¹ | 34.7 MHz | 62.6 MHz (63.7 MHz best on failing runs) | 1.8x |
| LUTs (placed, slice LUTs) | 17 477 (84 %) | **12 381 (59.5 %)** | −29 % |
| Logic LUTs only | 13 379 (Yosys LUT2..LUT6) | 12 247 | −8 % |
| LUT-RAM | 140 cells | 134 LUTs | ≈ |
| Flip-flops | 4 606 | 4 771 | +4 % |
| Block RAM | 21 RAMB36 + 2 RAMB18 | 21 RAMB36 + 12 RAMB18 (27 tiles) | +5 tiles |
| DSP48E1 | 4 | 5 | +1 |
| Occupied slices | n/a | 3 870 / 8 150 (47 %) | |
| On-chip power (vectorless estimate) | n/a | 0.272 W | |
| CoreMark/MHz on the board | 3.390, validated | **3.390, validated** | same |
| CoreMark (absolute) | 113 | **212** | 1.88x |
| v1 demo on the board | 9 / 10 | 9 / 10 | same |
| v2 demo on the board | 15 / 18 | 15 / 18 | same |
| Build time (one bitstream) | ~5 min (4-core container) | 10.6 min default, 13 min "perf" ² | 2-2.6x slower |

¹ openXC7: nextpnr's reported Fmax. Vivado: `1 / (period − WNS)` of the routed design at the
tightest passing target. Vivado stops optimising once the constraint is met, so this is a floor
for that build, not the true limit; the sweep below is what fixes the real limit.

² Synthesis + implementation + reports + bitstream, alone on 12 vCPUs (AMD EPYC, Vultr vhp-12c).
openXC7 is single-pass and was timed on 4 cores, so this row compares tools, not machines.

**Blunt reading.**
- Vivado is the better tool for this design by a wide margin: 29 % fewer placed LUTs and 1.88x the
  clock, so 1.88x the real CoreMark score from identical RTL.
- The "−29 % LUTs" is mostly packing: nextpnr's 17.5k counts every LUT site it occupied
  (route-throughs and partly used pairs); the logic itself is only 8 % smaller in Vivado. The
  clock is where Vivado really wins: its timing-driven placement, retiming and DSP/carry packing
  roughly halve the critical-path delay (openXC7: 28.8 ns, 75 % of it routing).
- Vivado spends more block RAM (10 extra RAMB18) and one more DSP, because it maps some small
  memories and a multiplier differently. The 35T still has 23 of 50 tiles free.
- Cycle behaviour is identical: CoreMark/MHz, cycle counts and every demo check match the openXC7
  board run and the Verilator model, as they must for a synchronous design meeting timing.
- The 4 failing demo checks are the same in both builds and are not tool issues: the Arty has no
  I2C EEPROM (2 checks), and the FPGA build has no clock gating, so WFI does not wait and the
  "clock gated" checks fail (see [`../arty/README.md`](../arty/README.md)).
- The "Performance" directives bought nothing here: at 58.8 MHz the default flow closed with
  slightly more slack (+0.168 ns vs +0.151 ns) in 19 % less time. They are kept because they did
  close 62.5 MHz; the default flow was not tried at 62.5 MHz.

## Clock sweep

The wrapper's PLL makes `clk = 1000 MHz / PLL_DIV`, so the reachable clocks are discrete. Each
divider is a full, separate build ([`sweep.sh`](sweep.sh)), because a design that meets 50 MHz
with slack says little about 66 MHz: Vivado only optimises toward the constraint it is given.

| PLL_DIV | Target | WNS (ns) | WHS (ns) | Result | Fmax estimate |
|---|---|---|---|---|---|
| 20 | 50.00 MHz | +0.779 | +0.061 | pass | 52.0 MHz |
| 17 | 58.82 MHz | +0.151 | +0.045 | pass, ran on board | 59.4 MHz |
| **16** | **62.50 MHz** | **+0.021** | +0.037 | **pass, ran on board** | 62.6 MHz |
| 15 | 66.67 MHz | −0.792 | +0.051 | fail | 63.3 MHz |
| 14 | 71.43 MHz | −1.748 | +0.047 | fail | 63.5 MHz |
| 13 | 76.92 MHz | −2.690 | +0.044 | fail | 63.7 MHz |
| 12 | 83.33 MHz | −3.884 | +0.044 | fail | 63.0 MHz |

Raw lines: [`results/sweep_summary.txt`](results/sweep_summary.txt). The failing runs all land at
about 63-64 MHz, so 62.5 MHz is the real ceiling of v2.1 on this part, not a sweep artefact.

**What limits it.** At 62.5 MHz the worst path is inside the MAC accelerator: the accumulator
register through three cascaded DSP48E1s and 13 CARRY4s into the Y-bank block RAM write port,
15.7 ns with 70 % in logic ([`results/critical_paths.rpt`](results/critical_paths.rpt)). Just
above it, at 66.7 MHz, the data-cache FSM's next-state logic (21 LUT levels, 80 % routing)
fails too. So raising the clock needs both the accelerator's multiply-accumulate pipelined and
the D-cache control path shortened; one fix alone moves the limit only to the other.

## On the board

[`results/board/`](results/board/): UART logs from the real Arty at 62.5 MHz (CoreMark, v1 demo,
v2 demo, LED show) and CoreMark at 58.8 MHz. The boot ROM's UART runs at f_clk / 868, i.e.
72 004 baud at 62.5 MHz, so the same firmware binaries as the openXC7 run work unchanged; the
host loader [`../arty/host/osoc_run.py`](../arty/host/osoc_run.py) just opens the port at that rate.

```
ONION: iterations=40 cycles=11799112 instret=10630099
ONION: CPI=1.109 CoreMark/MHz=3.390
Correct operation validated.
```

### Camera

![LED show at 62.5 MHz](results/video/vivado_62m5_leds.gif)

The site's camera filming the board while the 62.5 MHz bitstream runs the LED show (RGB LED LD0
colour test, then the chaser): [`results/video/`](results/video/) holds a 75 s clip
(it starts on the previous run, shows the reload and the new program), the GIF above and a
contact sheet. The matching UART console, from JTAG load to the end, is
[`results/board/ledshow_camera_62m5.log`](results/board/ledshow_camera_62m5.log).

The LED show doubles as a wall-clock check of the frequency. Its step delay is a fixed cycle
count (23 333 119 cycles, 700 ms at the 33.33 MHz it was written for), so one 14-step sweep
is 326 663 666 cycles. In the UART timestamps, 23 sweeps take 121 s, i.e. 5.26 s each, so

f = 326 663 666 / 5.26 s ≈ 62.1 MHz (± about 2 % from the 1 s timestamp resolution),

which agrees with the 62.5 MHz PLL setting. The same firmware takes 9.8 s per sweep on the
33.33 MHz openXC7 build; the camera shows the 1.88x faster chaser.

## v2.2 on the board (71.4 MHz)

The v2.2 build (U-mode + PMP, CLIC, PMU, packed SIMD) meets timing at 71.4 MHz and runs on
the same board. Logs in [`results/v2.2/board_71mhz/`](results/v2.2/board_71mhz/): CoreMark
3.367/MHz = **240 CoreMark** (11 878 431 cycles for 40 iterations, the simulator's count),
v1 demo 10/10, v2 demo 16/18 (the two I2C EEPROM checks: no EEPROM on the board), and the
v2.2 tests: [`clictest`](results/v2.2/board_71mhz/clictest_71m4.log) passed (interrupt
latency 12 cycles vectored, 10 common entry), [`pmutest`](results/v2.2/board_71mhz/pmutest_71m4.log)
passed (wake-up 6 cycles from sleep, 5 from stop, watchdog reset from stop) and
[`simdbench`](results/v2.2/board_71mhz/simdbench_71m4.log) passed bit-exact (SIMD 3.44× to
6.32× over RV32IM). The FPGA-timing baseline without the v2.2 features ran at 80 MHz:
[`results/v2.2-fpga/board_80mhz/`](results/v2.2-fpga/board_80mhz/) (269 CoreMark).
Details: `docs/v2.2/RESULTS.md`, `docs/fpga/v2.2-fpga.md`.

## Reproduce

```sh
make -C sw/bootrom                                   # boot ROM image read by $readmemh
source <vivado>/2026.1/Vivado/settings64.sh
fpga/vivado/sweep.sh "20 17 16 15" perf 3            # 3 builds in parallel
# or one build:
vivado -mode batch -source fpga/vivado/build.tcl -tclargs 16 fpga/vivado/build/div16 perf
```

Vivado 2026.1 needs a licence file even for the free tier: generate the no-charge
"Vivado Basic Tier License, Node Locked" on AMD's licensing site for the build machine's MAC
address and point `XILINXD_LICENSE_FILE` at it (the old WebPACK licence is not accepted).
A headless install with only the Artix-7 device family downloads 20.9 GB and takes 61 GB on disk.

Reports from the 62.5 MHz build: [`util.rpt`](results/util.rpt),
[`util_hier.rpt`](results/util_hier.rpt) (per-module), [`timing.rpt`](results/timing.rpt),
[`critical_paths.rpt`](results/critical_paths.rpt), [`power.rpt`](results/power.rpt),
[`clocks.rpt`](results/clocks.rpt).
