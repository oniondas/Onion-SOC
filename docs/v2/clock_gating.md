# v2 step 7: clock gating and WFI sleep

## Why
A flip-flop's clock pin draws energy on every edge, whether or not D differs from Q.
In v1 all 4 413 core flops were clocked every cycle. Using Sky130 HD tt Liberty numbers,
each `dfxtp_1` costs about 46.1 fJ per cycle at its CLK pin (40.3 fJ internal plus 5.8 fJ
C·V²). That puts a floor of 203 µW/MHz under v1, before any logic toggles or any
clock-tree buffer is counted.

Most of that state is written rarely:

| Group | Flops | Written when |
|---|---|---|
| register file x1..x31 | 992 | WB writes that word |
| BTB, 32 entries | 1 824 | a taken branch/jump updates that entry |
| BHT, 16 rows × 16 counters | 512 | a conditional branch resolves into that row |
| RAS, 4 entries | 120 | a call commits to that slot |
| divider datapath | 137 | a divide is running |
| CSR config (mie, mtvec, mscratch, mepc, mcause, mtval) | 160 | trap entry or CSR write |

Each group now gets its own clock through an integrated clock gate (ICG). The ICG's
enable is the same condition that used to drive the register's enable mux, so the
mux disappears too.

## How (`rtl/core/clk_gate.sv`)

![clock gating](../figures/clock_gating.svg)

`gclk = clk & en_l`, where `en_l` is `en` latched while `clk` is low. The enable comes
from logic clocked by the previous rising edge, so it can glitch during the high phase.
The latch is closed then, so `gclk` can only rise with `clk` and only for a full high
phase. There are three builds:

* **Sky130 (`-DSKY130`):** the library cell `sky130_fd_sc_hd__dlclkp_1`. OpenLane's CTS
  and STA see a real clock gate and check setup and hold on GATE.
* **Simulation (default):** a behavioural latch plus AND gate with the same function.
* **FPGA (`-DONION_NO_CG`):** `gclk = clk`, and every gated register keeps its enable.
  FPGA clocks have to stay on the global network. `onion_pkg::CG` selects between
  `if (en)` and an unconditional write, so the same RTL serves both builds.

**WFI sleep.** `sleep_q` is set by WFI and cleared by any pending enabled interrupt
(`csr.irq_wake`). The whole core then runs on `cclk = clk` gated by
`!sleep_q || irq_wake || rst`. Only `sleep_q` and the core ICG still see the free
clock. The demo firmware arms the timer and executes WFI. mtime advances 2 963 ticks
while mcycle advances 6, which proves the core clock really stops
(`sw/demo/main.c`, "WFI sleep").

## Results (measured)
Area is from `syn/area_sky130.sh` (Yosys 0.33 + ABC, Sky130 HD tt, synthesis only), with
the same RTL in both columns:

| | Gated (`SKY130`) | Same RTL, `ONION_NO_CG` | v2 step 6 | v1 |
|---|---|---|---|---|
| Cells | 23 821 | 28 111 | | 25 060 |
| Area (µm²) | **210 368** | 239 176 | 251 938 | 237 461 |
| Flops | 4 487 | 4 487 | 4 604 | 4 413 |
| ICGs | 86 | 0 | 0 | 0 |

Gating saves 12 % area compared with the ungated build of the same RTL. The cell count
drops by 4 290, which is the per-flop enable muxing, and 86 ICGs (17.5 µm² each) take its place. The gated
core is 11 % smaller than v1, even though it has a RAS, a pipelined multiplier, Zba/Zbb
and a burst-capable cache interface on top.

There is no performance cost: CoreMark and Dhrystone cycle counts are identical with and
without gating. CoreMark is 3.218/MHz at 40 iterations, "Correct operation validated".
All tests pass: 71/71 riscv-tests, all 17 cocotb suites, the demo and UART boot.

**Clock-pin energy, activity-weighted (`scripts/cg_power.py`, CoreMark 30 iterations):**

| Group | Flops | Clock duty | fJ/cycle (flops) | fJ/cycle (ICG CLK pins) |
|---|---|---|---|---|
| core clock (ungated pipeline, caches interface, CSR counters) | 741 | 100 % | 34 160 | 40 |
| register file | 992 | 2.1 % | 946 | 1 224 |
| BTB | 1 824 | 0.2 % | 184 | 1 264 |
| BHT | 512 | 1.0 % | 230 | 632 |
| RAS | 120 | 0.1 % | 6 | 158 |
| divider | 137 | ~0 % | 2 | 39 |
| CSR config | 160 | 0 % | 0 | 39 |
| **total** | 4 487 | | **39.0 µW/MHz** | |
| same flops, no gating | | | 206.9 µW/MHz | |
| v1 | | | 203.4 µW/MHz | |

That is an **81 % reduction of core clock-pin energy** while running CoreMark. In WFI sleep
the same model gives about 0.09 µW/MHz: one flop plus one ICG CLK pin.

**What this number is and is not.** It counts only the CLK pins of the leaf cells, using
exact per-ICG pulse counts from RTL simulation and exact flop counts per gated clock net
from the mapped Sky130 netlist. It leaves out clock-tree buffers and wires (these grow with
the number of leaves; gating also removes them downstream of a closed gate, so the real
saving is likely larger) and all data-path toggling. It is not a signoff power number.
A gate-level SAIF-annotated OpenSTA power run on the routed design is the next step for that.

## Cost and risks
* 86 ICGs add 86 × 39.5 fJ per cycle (≈ 3.4 µW/MHz). That is why BHT counters are gated
  per row of 16 and not one by one: per-counter ICGs would cost more than the 2-flop
  registers they gate.
* Gated clocks are skewed by one ICG delay. CTS balances them in OpenLane, and the
  routed timing is checked there (`syn/openlane`, which now elaborates with `-DSKY130`).
* The ungated build is kept and exercised (`make -C tb/verilator NOCG=1`), so the FPGA
  path stays tested.
