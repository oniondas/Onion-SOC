---
title: "OnionSoC v2.1 vs open-source RISC-V SoCs"
date: 2026-12-02
---

# OnionSoC v2.1 vs open-source RISC-V SoCs

Peers are the SoCs in the [awesome-riscv](https://github.com/suryakantamangaraj/awesome-riscv#socs) list. Numbers are
the projects' own published figures (sources below); **unknown** means none was found. OnionSoC numbers are from
`docs/GENERATIONS.md`.

| SoC | Core, ISA | Perf / MHz | Size, Fmax | Peripherals | Debug | Silicon | License |
|---|---|---|---|---|---|---|---|
| **OnionSoC v2.1** | own 5-stage, RV32IM + Zba/Zbb, branch prediction, 4 KB I$ + D$ | **3.39 CoreMark, 0.94 DMIPS** | 56.6 kGE core (Sky130 synth); 89.9 MHz tt / 47.2 MHz ss post-route Sky130; SoC 11.3k LUTs Artix-7 (synthesis only) | UART, GPIO, timer, SPI, I²C, 4× PWM, WDT, 2-ch DMA, IRQ ctrl, MAC accelerator; AXI4 | JTAG, debug 0.13.2 | no | Apache-2.0 |
| Shakti E-class SoC (Moushik) | Shakti E-class, 3-stage, RV32/64 | < 1 DMIPS | 75–100 MHz in SCL 180 nm silicon | 3× UART, 3× SPI, 2× I²C, 6× PWM, 16 GPIO, QSPI flash, 32-bit SDRAM | JTAG | **yes**, SCL 180 nm | unknown |
| Raven | PicoRV32, RV32IMC, multi-cycle (CPI ≈ 4) | 0.52 DMIPS (core) | 100 MHz, silicon | 16 GPIO, 2 ADC, 1 DAC, comparator, temp alarm, RC osc, SPI slave | no | **yes**, silicon-proven (efabless) | ISC |
| PicoSoC | PicoRV32, RV32IMC, multi-cycle | 0.52 DMIPS (core) | unknown for the SoC; core 761–2 019 LUTs | SPI flash (XIP, QSPI/DDR), UART | no | via Raven | ISC |
| IOb-SoC | VexRiscv, RV32IM(C) | unknown (core 1.21+ DMIPS) | unknown | UART, timer; AXI4 to external memory | unknown | unknown | MIT |
| Icicle 2 | own 6-stage, RV32I, no bypass | unknown (≤ 0.5 IPC in the demo SoCs) | core ~1 000 LC, 75 MHz iCE40 HX / 140 MHz ECP5 | Wishbone demo SoC per board | no | no | ISC |
| Riscy SoC | Icicle-derived 5-stage, **RV64I** | unknown | unknown ("synthesis currently fails" per README) | 8 KB shared RAM only | no | no | unknown |

**Blunt reading.**
* **Per clock, OnionSoC is far ahead of every SoC in this list**: none of them publishes CoreMark, and the
  ones with Dhrystone are at 0.52 (PicoRV32) or "< 1" (Shakti E-class). Only IOb-SoC's VexRiscv core (1.21+ DMIPS
  with no inlining) beats OnionSoC's 0.94 DMIPS.
* **On silicon, OnionSoC is behind**: Shakti (Moushik) and Raven are working chips; OnionSoC has a DRC/LVS-clean core
  layout and nothing taped out, and has not run on an FPGA board either.
* **Peripherals**: OnionSoC has more than PicoSoC, IOb-SoC, Icicle and Riscy, and DMA plus an accelerator that none of
  them have. Shakti's Moushik has more I/O instances (3 UART, 3 SPI, 2 I²C, SDRAM) and Raven has analog blocks
  (ADC/DAC) that OnionSoC lacks entirely.
* **Size**: the list's SoCs are tiny (PicoRV32 and Icicle cores are 1–2k LUTs). OnionSoC's 11.3k-LUT SoC is a much
  bigger design; that buys its performance, but it is ~5–11× the logic.
* **ISA**: no C, no U-mode, no PMP in OnionSoC. PicoRV32 and VexRiscv cores here run compressed code.

For context outside that list: the best-known open small RV32 cores score Hazard3 4.15, Ibex maxperf 3.13,
CV32E40P 3.11, VexRiscv 2.57 CoreMark/MHz, so OnionSoC (3.39) is second to Hazard3 there, while Ibex is about 1.7×
smaller (32.5 kGE) and both Ibex and Hazard3 ship in commercial chips.

## Sources

* List of SoCs: https://github.com/suryakantamangaraj/awesome-riscv (section "SoCs")
* Shakti E-class and Moushik (SCL 180 nm, 75–100 MHz, peripherals): https://shakti.org.in/tapeout.html ; E-class < 1 DMIPS/MHz: https://shakti.org.in/docs/Shakti-Overview.pdf ; SoC repo: https://gitlab.com/shaktiproject/cores/shakti-soc
* Raven (features, 100 MHz, silicon-proven, ISC): https://github.com/efabless/raven-picorv32
* PicoSoC (memory map, SPI flash controller, UART): https://github.com/YosysHQ/picorv32/tree/main/picosoc ; PicoRV32 (CPI ≈ 4, 0.516 DMIPS/MHz, LUT counts, ISC): https://github.com/YosysHQ/picorv32
* IOb-SoC (VexRiscv, UART, timer, AXI4 external memory, MIT): https://github.com/IObundle/iob-soc ; VexRiscv DMIPS: https://github.com/SpinalHDL/VexRiscv
* Icicle 2 (RV32I, 6-stage, logic cells and Fmax, riscv-formal, ISC): https://github.com/grahamedgecombe/icicle
* Riscy SoC (RV64I, 8 KB RAM): https://github.com/AleksandarKostovic/Riscy-SoC
* Context cores: Hazard3 https://github.com/Wren6991/Hazard3 ; Ibex https://github.com/lowRISC/ibex ; CV32E40P (CARRV 2021, Gallmann et al.) https://carrv.github.io/2021/papers/CARRV2021_paper_8_Gallmann.pdf
