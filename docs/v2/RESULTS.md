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
