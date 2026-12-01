# OnionSoC virtual dev board (browser)

`dist/onion-board.html` is one self-contained page: open it in any modern browser, no install.
It holds two chips, the **v1.0** RTL (git tag `v1.0`) and the **v2.1** RTL (this tree), each compiled
unmodified by Verilator to C++ and by Emscripten to WebAssembly, and clocked cycle by cycle
(about 0.3 to 2 million cycles per second in a browser, depending on chip and machine).

## What is real, what is board
| Part | Where it comes from |
|---|---|
| CPU, caches, bus, peripherals, accelerator, DMA, debug | `rtl/` unchanged (`rtl/files.f`), Verilator 5.020 |
| Block diagram, inspector, scope probe lanes | read-only probes listed in `sim/probes.txt`; `sim/gen_probes.py` turns them into a Verilator `public_flat_rd` config and a C++ table. No RTL edits |
| Activity counters (stage occupancy, stalls, cache hits, AXI handshakes, interrupts) | `count_activity()` in `sim/board.cpp`, sampled every clock cycle |
| LEDs, 7-seg, switches, buttons, USB-UART (115200 8N1, own baud clock), 2-ch 12-bit SPI DAC, v2: RGB LED on PWM, I2C EEPROM | `sim/board.cpp`, touches only `soc_top` pins |
| Firmware loading | RTL's own `$readmemh` back door (`+sram=`), same as `tb/verilator` |
| Firmware | `fw/*.c`, GCC, built per chip (`rv32im` / `rv32im_zba_zbb`) and per board clock (40 / 80 MHz) |

Board pin map: `gpio_o[7:0]` LEDs, `gpio_o[15:8]` / `[23:16]` 7-segment HEX0 / HEX1,
`gpio_i[15:8]` switches, `gpio_i[17:16]` buttons, `gpio_i[0]` boot strap tied low.

## Live block diagram
Every mark on it comes from the running RTL:
- **Pipeline stages**: the valid bit, PC and instruction of `d_q`, `e_q`, `m_q`, `w_q` (slice offsets
  are taken from Verilator's own declaration widths, so they follow each version's struct layout);
  bars are the share of cycles each stage held a valid instruction; stall labels are `g_stall`,
  `ld_use`, `mdu_stall`.
- **Caches**: hit rate from instructions delivered (`ic_valid`) vs refills (I-cache state entering
  `S_AR`), and D-cache accesses (`dc_req && !dc_stall`) vs fills (state entering `S_FILL_AR`).
- **Bus**: every `ARVALID & ARREADY` / `AWVALID & AWREADY` on a crossbar master port is logged with
  its cycle, address and burst length; the page decodes the address with the `soc_top` map and
  draws one dot per handshake, in cycle order. Slave boxes count data beats on the slave side.
- **Interrupts**: each line's rising edges and cycles high.
- **Inspector**: click a block to read its registers (CSRs, register file, FIFO levels, state
  machines, DMA channels...) with the RTL path of each.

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
