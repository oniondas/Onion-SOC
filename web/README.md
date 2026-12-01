# OnionSoC virtual dev board (browser)

`dist/onion-board.html` is one self-contained page: open it in any modern browser, no install.
It runs the **unmodified OnionSoC SystemVerilog RTL**, compiled by Verilator to C++ and by Emscripten
to WebAssembly, clock cycle by clock cycle (about 2-3 million cycles per second in a browser, roughly
15-30x slower than the silicon would run at 40-80 MHz).

## What is real, what is board
| Part | Where it comes from |
|---|---|
| CPU, caches, bus, UART, GPIO, timer, SPI, INTC, MAC accelerator | `rtl/` unchanged (`rtl/files.f`), Verilator 5.020 |
| Display probes (irq lines, accel busy, write-back stage, minstret) | `sim/probes.vlt`: Verilator `public_flat_rd`, read-only, no RTL edits |
| LEDs, 7-seg, switches, buttons, USB-UART (115200 8N1, own baud clock), 2-ch 12-bit SPI DAC | `sim/board.cpp`, touches only `soc_top` pins |
| Firmware loading | RTL's own `$readmemh` back door (`+sram=`), same as `tb/verilator` |
| Firmware | `fw/*.c`, GCC rv32im, built for 40 MHz and 80 MHz board clocks |

Board pin map: `gpio_o[7:0]` LEDs, `gpio_o[15:8]` / `[23:16]` 7-segment HEX0 / HEX1,
`gpio_i[15:8]` switches, `gpio_i[17:16]` buttons, `gpio_i[0]` boot strap tied low.

## Programs
- `chaser.c`: LED chaser stepped by the machine-timer interrupt, absolute deadlines.
- `buttons.c`: GPIO rising-edge interrupts via the interrupt controller.
- `fir.c`: 20 kHz real-time 31-tap FIR on the MAC accelerator (or in software, SW0), input/output to the SPI DAC from a timer ISR, double-buffered; shows CPU load.
- `shell.c`: UART-RX-interrupt shell: integer calculator, fib, primes with CPI, accelerator dot product.

## Timing
Times are cycles x board clock period. 40 MHz meets core setup at tt/ss/ff; 80 MHz is the signed-off
12.5 ns constraint at tt only (see `openlane/results/SUMMARY.md`). Only the core is laid out so far.

## Build
```
source ~/emsdk/emsdk_env.sh      # Emscripten (tested with 4.x/emcc 7.0.1 from emsdk "latest")
web/build.sh                     # needs riscv64-unknown-elf-gcc, verilator 5.x, python3
```
Verilator 5.020 predates WebAssembly, so the build passes `-DVL_IGNORE_UNKNOWN_ARCH` and two
missing standard includes; nothing in the generated model is edited.
`sim/test_native.cpp` runs the same board model natively for a cycle-count cross-check.
