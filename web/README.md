# OnionSoC virtual dev board (browser)

`dist/onion-board.html` is one self-contained page: open it in any modern browser, no install.
It holds two chips, the **v1.0** RTL (git tag `v1.0`) and the **v2.1** RTL (this tree), each compiled
unmodified by Verilator to C++ and by Emscripten to WebAssembly, and clocked cycle by cycle
(about 0.3 to 2 million cycles per second in a browser, depending on chip and machine).

## What is real, what is board
| Part | Where it comes from |
|---|---|
| CPU, caches, bus, peripherals, accelerator, DMA, debug | `rtl/` unchanged (`rtl/files.f`), Verilator 5.020 |
| Live view, inspector, scope probe lanes | read-only probes listed in `sim/probes.txt`; `sim/gen_probes.py` turns them into a Verilator `public_flat_rd` config and a C++ table. No RTL edits |
| Activity counters (stage occupancy, stalls, cache hits, AXI handshakes, interrupts) | `count_activity()` in `sim/board.cpp`, sampled every clock cycle |
| LEDs, 7-seg, switches, buttons, USB-UART (115200 8N1, own baud clock), 2-ch 12-bit SPI DAC, v2: RGB LED on PWM, I2C EEPROM | `sim/board.cpp`, touches only `soc_top` pins |
| Firmware loading | RTL's own `$readmemh` back door (`+sram=`), same as `tb/verilator` |
| Firmware | `fw/*.c`, GCC, built per chip (`rv32im` / `rv32im_zba_zbb`) and per board clock (40 / 80 MHz) |

Board pin map: `gpio_o[7:0]` LEDs, `gpio_o[15:8]` / `[23:16]` 7-segment HEX0 / HEX1,
`gpio_i[15:8]` switches, `gpio_i[17:16]` buttons, `gpio_i[0]` boot strap tied low.

## Inside the chip, live
**Show chip live** (or a click on the chip) opens one figure of the whole chip: `docs/figures/soc_live.svg`
(`soc_live_v1.svg` for the v1.0 chip), drawn by `blocks.py` in the same kit as the other figures. It puts the
core pipeline, both caches, the crossbar, the slave bridges and every slave on one sheet, and writes each
state machine's states inside its block. On the page it is drawn dark with neutral grey blocks; activity is
an outline, never a tinted fill.
The page finds the blocks and wires in the figure by their titles, labels and where the wires end,
and lays highlights over them. Every highlight comes from the running RTL:
- **Bus and slaves**: one dot per `ARVALID & ARREADY` / `AWVALID & AWREADY` on a crossbar master port, logged
  with its cycle, address and burst length, drawn from that master to the slave the `soc_top` address
  map decodes it to, in cycle order. Blocks are outlined by what they did since the last screen update
  (instructions retired, cache refills, data beats on each slave port); interrupt lines light while high.
- **Core pipeline**: the valid bit, PC and instruction of `d_q`, `e_q`, `m_q`, `w_q` (slice offsets
  from Verilator's own declaration widths, so they follow each version's struct layout), the EX unit
  the EX instruction uses, forwarding picked with `core.sv`'s rule (MEM result unless a load or a
  multiply, else WB), `id_redirect`, `redir_q`, `mem_redirect`, cache misses and the stall cause.
  This view is one clock cycle, with no afterglow: slow the clock or use **+1 clock** to follow it.
- **State machines** (the state names in each block): `track_fsms()` in `sim/board.cpp` reads every FSM's state register each
  cycle (I$, D$, DMA, divider, crossbar, the bus bridges, UART RX/TX, SPI, I2C, MAC, JTAG TAP,
  interrupt controller) and keeps a mask of the states each one passed through. The state it holds
  now is marked, the ones it passed through since the last screen update are shaded. Two are not
  single registers in the RTL and are derived: the trap state (from `take_trap` and `mret_take`)
  and the pipeline-control cause (the highest-priority stall/flush signal active, in `core.sv`'s order).
- **Inspector**: tap a block to read its registers (CSRs, register file, FIFO levels, state
  machines, DMA channels...) with the RTL path of each, and the last 14 cycles of the pipeline.

## Programs
- `chaser.c`: LED chaser stepped by the machine-timer interrupt, absolute deadlines.
- `buttons.c`: GPIO rising-edge interrupts via the interrupt controller.
- `fir.c`: 20 kHz real-time 31-tap FIR on the MAC accelerator (or in software, SW0), I/O on the SPI DAC.
- `shell.c`: UART-RX-interrupt shell: integer calculator, fib, primes with CPI, accelerator dot product.
- `v2board.c` (v2 only): RGB LED on PWM, boot counter in the I2C EEPROM, watchdog timeout / bad key.

## Timing
Times are cycles x board clock period. 40 MHz meets core setup at tt/ss/ff; 80 MHz is the signed-off
12.5 ns constraint at tt only (see `openlane/results/SUMMARY.md`). Only the core is laid out so far.

## Build
```
source ~/emsdk/emsdk_env.sh      # Emscripten (tested with emsdk "latest", emcc 4.x)
web/build.sh                     # needs riscv64-unknown-elf-gcc + picolibc, verilator 5.x, python3, git
UI_ONLY=1 web/build.sh           # re-pack the page only, reusing the last chip builds
```
Verilator 5.020 predates WebAssembly, so the build passes `-DVL_IGNORE_UNKNOWN_ARCH` and two
missing standard includes; nothing in the generated model is edited. The v1 chip is built from
`git archive v1.0`. `sim/test_native.cpp`, `sim/test_v2_native.cpp` and `sim/test_activity.cpp`
run the same board model natively for cycle-count and counter cross-checks.
