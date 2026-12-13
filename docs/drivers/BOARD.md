# The drivers on the Arty board

`sw/drvtest` and `sw/drvbench` were written against the simulation bench
(`tb/cocotb_sys`), which plays the other side of every peripheral: a UART
sender, an SPI slave, an I2C EEPROM, pulses on GPIO pins. On 13 Dec 2026 both
ran on a real Digilent Arty A7-35T (the remote board at fpgas.online, pi3) with
the 71.43 MHz Vivado build of v2.2 (`fpga/vivado`, `PLL_DIV=14`). This page is
what changed to make that possible, what the board found, and the numbers.

Logs: `fpga/vivado/results/v2.2/board_71mhz/drvtest_71m4.log`,
`drvbench_71m4.log`.

## Board builds

```sh
make -C sw/drvtest  BOARD=1      # -> sw/drvtest/build-board/drvtest.bin
make -C sw/drvbench BOARD=1      # -> sw/drvbench/build-board/drvbench.bin
python3 fpga/arty/host/osoc_run.py drvtest.bin --bit top.bit --baud 82291 --secs 60 --reload \
    --send "@UART_POLL_RX=<64 bytes, hex>" --send "@UART_IRQ_RX=<200 bytes i*37+11, hex>"
python3 fpga/arty/host/osoc_run.py drvbench.bin --bit top.bit --baud 82291 --until "BENCH DONE"
```

What `BOARD=1` changes:

| Simulation bench | Board replacement |
|---|---|
| console on the simulator's `PUTC` register | console on the UART at the boot ROM's divisor 867 (f/868 = 82 291 Bd) |
| bench drives GPIO 4-7, pulses GPIO 4 | `arty_top.sv` loopback: `gpio_i = rotl(gpio_o, 8)`, so the firmware drives `gpio_o[31:28]` and pulses `gpio_o[28]` itself |
| bench SPI slave answers `0xC3 ^ 29i` | `MISO = MOSI`: the firmware expects its own bytes back |
| bench I2C EEPROM at 0x50 | no device, lines pulled up: the test checks that every access ends in a clean `DRV_ENACK` with the bus released, polled and async |
| bench sends bytes at 20 Mbaud | `osoc_run.py --send` sends them at the console rate when the marker line appears; the firmware waits up to 200 ms for them |
| drvbench prints as it goes | lines are buffered in RAM (`console_redirect`) and printed at the end, because the benchmark reprograms the UART it would print on; UART RX and I2C benchmarks are skipped |

`SOC_CLK_HZ` stays at 100 MHz in both board builds on purpose. Every check and
every benchmark is in clock cycles, so with the same divisors the expected
numbers are the simulation's; only the line rates on the wire scale by
71.43/100.

## Results

**drvtest: 59 checks pass, 0 fail, across the two watchdog resets** (the
simulation build has 63; the board build swaps the EEPROM read/write checks
for NACK checks). Pin 4 edge to GPIO callback, through the pad synchroniser
and the CLIC: 136 cycles warm (295 on the first, cold, edge).

**drvbench: board = RTL simulation.** The same `drvbench.bin` was also run in
the Verilator model (`tb/verilator`, `NOCG=1`, the FPGA build's clocking):

| Benchmark (cycles) | Arty | Verilator, same binary | published (cocotb, sim build) |
|---|---:|---:|---:|
| `gpio_set`, raw / driver | 7.34 / 7.50 | 7.29 / 7.45 | 7.4 / 7.4 |
| `gpio_toggle`, raw / driver | 13.4 / 20.8 | 13.3 / 20.7 | 13.4 / 22.6 |
| 64-bit time read, raw / driver | 14.7 / 29.6 | 14.7 / 29.5 | 14.6 / 27.8 |
| UART byte, raw / driver | 15.6 / 26.0 | 15.6 / 25.9 | 15.6 / 25.9 |
| SPI byte at f/6, raw / driver | 71.5 / 82.7 | 71.5 / 82.6 | 71.4 / 80.5 |
| DMA 1 word, raw / driver | 46.7 / 97.8 | 49.5 / 97.6 | 49.4 / 99.6 |
| IRQ latency, CLIC vectored | **16** | 16 | 16 |
| IRQ latency, CLIC common entry | 43 | 43 | 44 |
| IRQ latency, CLINT direct | 40 | 37 | 36 |
| timer compare to handler | 45 | 46 | 44 |
| 4 KB copy: byte loop / word loop | 118 818 / 15 082 | 118 818 / 15 079 | 118 818 / 15 079 |
| 4 KB `dma_memcpy` (cached) / scratchpad to scratchpad | 5 474 / 2 846 | 5 473 / 2 848 | 5 463 / 2 854 |
| UART TX 256 B at "1 Mbaud": polled / IRQ / DMA | 256 351 / 263 383 / 260 118 | identical | 256 370 / 262 546 / 259 661 |
| SPI 256 B at f/6: polled / IRQ (CPU free) | 26 304 / 36 558 (12.5 %) | 26 301 / 36 558 | 26 292 / 37 229 (12.2 %) |

Every difference is a few cycles of start-up state (the board arrives from the
boot ROM loader with warm caches and a different `mtime`) or a code-layout
shift from the board build; nothing scales with the clock. The driver overhead
of 9-13 cycles per call and the 16-cycle vectored latency hold on silicon.

## What the board found

1. **UART driver bug (fixed in `sw/drivers/uart.c`).** Bytes queued with
   `uart_write()` or `printf` while `uart_write_dma()` was feeding the FIFO
   were stranded: the DMA-complete branch of the ISR switched the TX
   interrupt off without looking at the ring, so the next `uart_flush()` spun
   forever. The simulation never hit it because its console was the `PUTC`
   register, not the UART. Reproduced in Verilator at the board's baud rate
   (instruction trace: stuck in `uart_flush`, ring head != tail, TX interrupt
   off), fixed by leaving the interrupt on when the ring is not empty.
2. **`uart_write_dma()` returns `DRV_EBUSY` while the TX ring holds data**, by
   design. On the board the marker line printed just before it was still in
   the ring; the test now calls `uart_flush()` first. Anyone mixing `printf`
   and DMA TX on one UART must do the same.
3. **The watchdog test stopped the (unlocked) watchdog only after its last
   `printf`.** Instant in simulation; on the board that `printf` waits about 6 ms
   for the UART, longer than the 20 000-cycle period, so the chip reset in the
   middle of the line. The test now stops it first. It also had only 1 000
   cycles of warning before the timeout, which a layout change made too short
   even in simulation; it now has 3 000.
4. **A reset that cuts a character off mid-frame garbles what the host sees
   next** (here, the boot ROM's `OSOC`, so the loader never re-sent the image).
   The board build leaves 20 character times of idle line before every
   intentional reset, and the "warning callback ran" note goes into the
   scratchpad instead of the UART.
