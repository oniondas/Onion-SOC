# OnionSoC v2: measured results, step by step

Every row is measured on this repository at that commit: CoreMark (30 iterations, CRCs
validated, v2 flags `-O3 -funroll-all-loops -fschedule-insns -fsched-pressure`), Dhrystone
(strict `-O2 -fno-inline`, 500 runs), cycle counts from the Verilator model of the full SoC,
and same-library synthesis area of the core (`syn/area_sky130.sh`: Yosys 0.33 + ABC, Sky130 HD
tt, synthesis only). Post-route Fmax comes only from OpenLane runs and is listed separately.

| Step | CoreMark/MHz | DMIPS/MHz (strict) | Dhrystone mispredicts | Core area (µm²) | Flops | riscv-tests |
|---|---|---|---|---|---|---|
| v1 (`-O2`) | 2.711 | 0.855 | 23.8 % | 237 461 | 4 413 | 50/50 |
| 1. compiler flags | 2.966 | 0.855 | 23.8 % | 237 461 | 4 413 | 50/50 |
| 2. RAS + ID redirect | 2.996 | 0.889 | 6.2 % | 249 731 | 4 630 | 50/50 |
| 3. pipelined MUL | 3.081 | 0.890 | 6.2 % | 245 757 | 4 566 | 50/50 |
| 4. registered EX redirect | 3.034 | 0.879 | 6.2 % | 249 750 | 4 599 | 50/50 |
| 5. AXI4 bursts + CWF I-cache | 3.146 | 0.881 | 6.2 % | 249 750 (core unchanged) | 4 599 | 50/50 |
| 6. Zba + Zbb (`-march=rv32im_zba_zbb`) | 3.217 | 0.889 | 6.3 % | 251 938 | 4 604 | 71/71 (+21 Zb) |
| 7. clock gating (86 ICGs) + WFI sleep | 3.218 | 0.889 | 6.3 % | **210 368** (239 176 ungated) | 4 487 | 71/71 |

Step 7 core clock-pin energy on CoreMark: **39.0 µW/MHz vs 206.9 ungated (−81 %)**, v1 203.4
(leaf CLK pins only, Liberty energies × simulated ICG activity; see clock_gating.md).
CoreMark from step 7 on is 40 iterations (30 now finish in under 10 M cycles).

## Blocks B1–B5 (peripherals, DMA, debug)

| Step | CoreMark/MHz | DMIPS/MHz | Core area (µm²) | Flops | riscv-tests | System tests |
|---|---|---|---|---|---|---|
| B1–B4 + SoC integration (I2C, PWM, WDT, DMA) | 3.218 | 0.889 | 210 368 (core unchanged) | 4 487 | 71/71 | all pass |
| B5 debug + JTAG (core run control + register port) | 3.218 | 0.889 | **213 920** (+3 552, +1.7 %) | 4 528 | 71/71 | all pass, 39 JTAG checks |

Block areas, same method (`syn/area_periph.sh`, Sky130 HD tt, synthesis only):

| Block | Cells | Area (µm²) | Flops | Notes |
|---|---|---|---|---|
| I2C | 523 | 4 367 | 99 | |
| PWM (4 ch) | 1 821 | 14 247 | 297 | |
| WDT | 1 019 | 8 078 | 172 | |
| DMA (2 ch), v2 | 8 791 | 79 788 | 1 510 | 38 % of the core: 64 B read + 64 B write buffer + strobes in flops |
| **DMA (2 ch), v2.1** | 5 184 | **55 047** | 929 | write beats computed from the read buffer; same cycles (BLK 8 option: 37 966) |
| JTAG DTM | 597 | 6 155 | 151 | |
| Debug Module | 1 142 | 8 753 | 164 | |
| UART (v1, for scale) | 1 389 | 16 487 | 411 | |
| SPI (v1, for scale) | 479 | 3 836 | 88 | |

Measured block results:

| Block | Result |
|---|---|
| FIR on the accelerator | software 56 647 cycles; CPU copies 9.55×; DMA via cached SRAM 18.6× (v2). **v2.1: 32.5×** with the samples in the 8 KB uncached scratchpad and the accelerator's packed view (target ≥ 30× met; via cached SRAM + packed: 26.8×). See dma.md |
| WFI while the DMA runs | core clocked 251 of 1 354 cycles |
| DMA vs a cache-hot CPU memcpy | **no faster** (1 268 + 2 283 flush cycles vs 1 298). DMA helps by offloading the CPU and with uncached targets |
| PWM pins | duty and dead time exact (27/67 clk pulses, 3 clk gap, 0 overlap) |
| I2C | 8-byte EEPROM write and read-back with a C++ I2C target |
| Debug | stock OpenOCD 0.12 + GDB work: halt, step, software breakpoints, register and memory access, reset |
