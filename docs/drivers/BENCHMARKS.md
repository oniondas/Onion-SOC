# Driver benchmarks

All numbers come from `sw/drvbench` running on the v2.2 RTL in a cycle-accurate
Verilator simulation (`tb/cocotb_sys/test_bench.py`), core clock 100 MHz
nominal. The core, caches and buses are synchronous, so cycle counts carry
over to the board unchanged and only times in microseconds scale with the real
clock (71.43 MHz in the Vivado build). That was checked on a real Arty A7 on
13 Dec 2026: the board build of `drvbench` gives the same cycle counts as the
RTL simulation to within a few cycles; see [BOARD.md](BOARD.md). Raw results:
`tb/cocotb_sys/logs/bench.json` after a run.

Reproduce:

```sh
make -C sw/drvbench
cd tb/cocotb_sys && make MODULE=test_bench PLUSARGS=+sram=$PWD/../../sw/drvbench/build/drvbench.hex
sh sw/drvbench/size.sh
```

## Method

* **Cycles** are `mcycle` differences read by the firmware.
* **CPU free** = iterations of a calibrated work loop that runs while the
  transfer is in flight, times the loop's cost per iteration (measured the same
  way with nothing else running: 6.0 cycles), divided by the transfer's
  elapsed cycles. Interrupt and DMA overhead appear as missing iterations. The
  UART RX test waits with a different loop and calibrates that loop itself
  (18.0 cycles per iteration).
* **Clocked** = fraction of the elapsed time the core clock was running, from
  the PMU's sleep counter.
* Pin-level numbers (GPIO latency, alarm period, PWM) are measured by the
  testbench on the SoC's pins, in `test_drivers.py`.

## Per-call cost: raw registers vs driver

Cycles per call, measured over 64 calls (loop overhead included in both).

| Operation | raw | driver |
|---|---|---|
| gpio_set (one store) | 7.4 | 7.4 |
| gpio_toggle | 13.4 | 22.6 |
| 64-bit time read | 14.6 | 27.8 |
| UART byte, FIFO not full | 15.6 | 25.9 |
| SPI byte at 16.7 MHz | 71.4 | 80.5 |
| DMA 1 word, start + wait | 49.4 | 99.6 |

`gpio_set` is an inline function and costs nothing. The 64-bit time read is
slower because the driver does the tear-free high-low-high read (the raw code is
the naive two reads, which can return a wrong value at a carry). The DMA call
adds argument checks, status clearing and the bus-error check.

## Interrupt latency (event to first C instruction)

| Path | cycles |
|---|---|
| CLIC vectored (`irq_attach_vectored`, `interrupt` attribute) | 16 |
| CLINT direct `mtvec` (v2.1 style) | 36 |
| CLIC common entry (`irq_attach`, plain C handler) | 44 |
| Timer compare to handler, common entry | 44 |

GPIO pin edge to callback-driven pin change, common entry: 185 (cold I-cache),
83, 81 clocks.

## Transfers

| Transfer | polled | interrupt | DMA | CPU free, IRQ | CPU free, DMA |
|---|---|---|---|---|---|
| UART TX 128 B, 115 200 Bd | 1 111 280 | 1 114 604 | 1 113 309 | 99.4 % | 99.7 % |
| UART TX 256 B, 1 Mbaud | 256 370 | 262 546 | 259 661 | 95.7 % | 98.3 % |
| UART RX 128 B, 1 Mbaud | 127 000 | 126 868 | - | 89.1 % | - |
| SPI 256 B, 16.7 MHz | 26 292 | 37 229 | - | 12.2 % | - |
| SPI 64 B, 1 MHz | 57 809 | 60 360 | - | 86.5 % | - |
| I2C read 32 B, 398 kHz | 81 523 | 84 108 | - | 93.3 % | - |
| I2C read 32 B, 971 kHz | 34 486 | 36 291 | - | 86.9 % | - |

Interrupts per transfer: UART TX 115 200 Bd 9, 1 Mbaud 17 (one per 16 bytes);
UART RX 128 (one per byte). Queueing 128 bytes into the TX ring takes
2 871 cycles.

UART TX with interrupts and `PMU_WAIT_UNTIL` (core asleep while waiting): core
clock running 0.5 % of the time at 115 200 Bd, 4.4 % at 1 Mbaud.
`timer_sleep_ticks(3199)`: core clocked for 324 cycles.

## Memory copy, 4 KB

| Method | cycles |
|---|---|
| CPU, byte loop | 118 818 |
| CPU, word loop | 15 079 |
| `dma_memcpy` (cached SRAM, includes clean + invalidate) | 5 463 |
| `dma_memcpy_async` + wait (CPU free 35.2 %) | 6 171 |
| DMA scratchpad to scratchpad (no cache maintenance) | 2 854 |

## Code size (`.text`, gc-sections)

| Build | -O2 | -Os |
|---|---|---|
| Small app (UART hello, GPIO, delay), raw registers | 1 024 | 1 004 |
| Same app with the drivers | 5 316 | 5 236 |

Whole library at -Os: uart 2 252, i2c 1 800, dma 1 168, timer 1 096, pwm 772,
spi 752, irq 564 + entry 320, wdt 340, gpio 308, pmu 140 bytes.

## Findings

1. **Driver overhead per call is 9-13 cycles** (50 for a DMA start/wait).
   Against any real transfer that is noise. The ported v2demo FIR benchmark
   reports 15.17x with the drivers against 15.98x with raw register code.
2. **Code size is the real cost: 5.2x** for a small app. Most of it is the
   interrupt and DMA paths and error handling the app may never use. A part with
   4 KB of program memory would need a polled-only build.
3. **Interrupts win only when events are far apart.** UART and I2C leave
   87-99 % of the CPU free. SPI at 16.7 MHz is 42 % *slower* with an interrupt per
   byte and leaves 12 % free, because one interrupt costs more than one byte
   takes on the wire. Use polling for fast SPI.
4. **The FENCE.I tax.** v2.2 has no D-cache-only clean or invalidate (no
   Zicbom), so every DMA buffer hand-off is a `FENCE.I`, which also empties the
   I-cache. The cached 4 KB DMA copy costs about 2 600 cycles more than the
   same copy in the uncached scratchpad. Put DMA buffers in the scratchpad.
5. **The CLIC common entry (44 cycles) is slower than the old CLINT path
   (36)** because it saves `mepc`/`mcause` to allow preemption. Vectored entry
   (16) is the fix for a latency-critical source.
6. **Hardware limits the drivers now, not the software:** the UART RX
   interrupt fires once per byte (no FIFO threshold or idle timeout), the DMA
   has no peripheral request lines (so no SPI DMA, and UART DMA in 16-byte
   chunks), and cache maintenance is all-or-nothing. These are the v3
   candidates.
