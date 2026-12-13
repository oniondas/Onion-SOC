# OnionSoC driver layer (`sw/drivers/`)

A small, hand-written C driver library for every OnionSoC v2.2 peripheral. One
header + one source per block, no dynamic memory, no RTOS, no vendor HAL. Each
header starts with a block comment that explains how the hardware works, the
maths behind the configuration registers, and why the driver is built the way
it is. This page is the map; the headers are the reference.

Benchmarks (driver vs raw register code, polled vs IRQ vs DMA, latency, free
CPU, code size) are in [BENCHMARKS.md](BENCHMARKS.md).

## Design rules

| Rule | Why |
|---|---|
| Every call returns `drv_err_t` (`DRV_OK`, `DRV_EINVAL`, `DRV_EBUSY`, `DRV_ETIMEOUT`, `DRV_ENACK`, `DRV_EARB`, `DRV_EBUS`) when it can fail | A bus hang or a missing I2C target must never become an infinite loop. |
| Configuration takes physical units (baud, Hz, ns, µs, permille) and reports the value actually reached | The divisor maths lives in one place and is checked (UART refuses > 2 % baud error). |
| No 64-bit divides | `__udivdi3` alone is ~2.5 KB on RV32. Q16 fixed point and 32-bit rearrangements are used instead. |
| Blocking, interrupt and DMA paths share one config call | The benchmarks change only the transfer path. |
| Interrupt handlers are plain C functions registered at run time | `irq_attach()` writes the CLIC vector table and runs `FENCE.I`, so no linker tricks are needed. |
| Shared state between ISR and thread code is either single-producer/single-consumer or guarded by `irq_save()` | See `ringbuf.h` for the reasoning. |

## Modules

| Module | What it gives you | CLIC ID |
|---|---|---|
| `csr.h` | `csr_read/write/set/clear`, `irq_save/irq_restore`, `cycles()`, `cycles64()` (hi-lo-hi read), `wfi()` | - |
| `cache.h` | `dcache_clean()`, `dcache_invalidate()`, `icache_sync()`. On v2.2 all three are `FENCE.I` (no Zicbom), see the "FENCE.I tax" in BENCHMARKS.md | - |
| `ringbuf.h` | Lock-free SPSC byte ring with free-running head/tail counters | - |
| `irq.h/.c`, `irq_entry.S` | CLIC set-up (8 levels), `irq_attach()` through the preemptible common entry (mnxti loop, tail-chaining), `irq_attach_vectored()` for hardware vectoring (shv), thresholds, weak `exc_handler()` | all |
| `timer.h/.c` | 64-bit time base, `delay_us/ms/ticks`, one-shot `timer_alarm_at()`, drift-free `timer_periodic()`, `timer_sleep_ticks()` (WFI) | 7 (MTI) |
| `gpio.h/.c` | Atomic set/clear, masked write, `gpio_toggle()`, per-pin edge callbacks with one shared ISR | 17 |
| `uart.h/.c` | `uart_config(baud, flags, level)`, polled byte/block I/O, 256-byte TX/RX rings driven by IRQ, `uart_write_dma()` (16-byte chunks per TX-empty IRQ), `uart_on_tx_complete()`, overrun statistics | 16 |
| `spi.h/.c` | `spi_config(max_hz, mode, &actual)` (modes 0-3, MSB/LSB first), `spi_xfer()`, `spi_xfer_async()` (one byte per IRQ) | 18 |
| `i2c.h/.c` | `i2c_config(max_hz)`, `i2c_write/read/write_read/probe` with repeated start, NACK/arbitration/timeout errors, `i2c_transfer_async()` FSM | 20 |
| `pwm.h/.c` | `pwm_config(freq, center)`, duty in permille or raw compare, complementary outputs + dead time in ns, period callback | 21 |
| `wdt.h/.c` | `wdt_start(timeout, window, flags)`, `wdt_start_ms()`, early-warning callback, `wdt_kick()`, reset cause that survives the reset, lock | 22 |
| `dma.h/.c` | `dma_start/wait`, `dma_memcpy()` with cache maintenance, `dma_memcpy_async()` / `dma_start_async()` with completion callbacks | 23 |
| `pmu.h/.c` | `pmu_sleep()` (WFI), `pmu_stop()` (deep stop), sleep-on-exit, peripheral clock enables, `PMU_WAIT_UNTIL(cond)` race-free idle idiom, sleep statistics | - |
| `console.c` | `lib_putc()` to the simulator console (`-DCONSOLE_SIM`) or the UART | - |

## Using it

```make
DRV := ../drivers
include $(DRV)/drivers.mk
SRCS   += main.c $(DRV_SRCS)
CFLAGS += $(DRV_CFLAGS) -DSOC_CLK_HZ=100000000u -ffunction-sections -fdata-sections
LDFLAGS += -Wl,--gc-sections
```

```c
#include "drivers.h"

static void tick(void) { gpio_toggle(1u << 0); }

int main(void) {
    irq_init();
    uart_config(115200, UART_RX_IRQ | UART_TX_IRQ, 1);
    gpio_output(0xFF);
    timer_init(1000000);                 // 1 µs ticks
    timer_periodic(500000, tick, 2);     // LED0 at 1 Hz
    irq_global_enable();
    for (;;) {
        int c = uart_read_byte();
        if (c >= 0) uart_write_byte((uint8_t)c);   // echo
        else        pmu_sleep();
    }
}
```

`SOC_CLK_HZ` must match the real core clock (100 MHz in simulation, 71.43 MHz
or 80 MHz for the Vivado Arty builds, 33.33 MHz for the openXC7 build).

Ported firmware that uses the drivers: `sw/v2demo` (all v2 peripherals, DMA
FIR, sleep), `sw/fpga/ledshow` (board LED demo), `sw/drvtest` (system test),
`sw/drvbench` (benchmarks). `make BOARD=1` builds the last two for the Arty
board; results from a real board are in [BOARD.md](BOARD.md).

## Things the hardware forces on the driver (read before writing your own)

1. **The CLIC vector table is fetched through the I-cache.** Writing an entry
   is a data store; without `FENCE.I` the core can jump to the old entry.
   `irq_attach()` does this for you. Attach handlers at init time, not inside a
   timed path: each attach costs a full I-cache refill.
2. **Peripheral interrupts are level-triggered.** Clear the cause in the
   peripheral (read RX data, write STATUS, W1C), not in the CLIC, or the
   interrupt fires again immediately.
3. **SPI `CTRL` writes are ignored while a transfer is running.** The async
   path clears DONE, enables the interrupt, and only then writes DATA.
4. **The DMA has no peripheral request lines.** It cannot pace itself to a
   FIFO, so UART TX DMA moves exactly 16 bytes (the FIFO depth) per TX-empty
   interrupt and SPI cannot use DMA at all.
5. **The UART RX interrupt has no FIFO threshold or idle timeout.** It fires
   once per received byte.
6. **There is no D-cache-only clean or invalidate.** Every DMA buffer handoff
   costs a `FENCE.I`, which also throws away the I-cache.
7. **WFI wakes on any enabled pending interrupt, even with `mstatus.MIE = 0`.**
   `PMU_WAIT_UNTIL()` uses this: disable interrupts, test the condition, WFI,
   re-enable. No wake-up can slip between the test and the sleep.

## Verification

Firmware-level cocotb tests run the real RTL (Verilator) with behavioural
models on the pins: a UART decoder/encoder, an SPI slave for all four modes, a
bit-level 24C02 EEPROM on the open-drain I2C bus, GPIO loop-back and PWM edge
capture.

```sh
python3 tb/cocotb_sys/run.py          # builds sw/drvtest, runs test_drivers (~20 s)
cd tb/cocotb_sys && make MODULE=test_bench PLUSARGS=+sram=$PWD/../../sw/drvbench/build/drvbench.hex
sh sw/drvbench/size.sh                # code size, raw vs driver build
```

Needs `riscv64-unknown-elf-gcc` (13.x), Verilator 5.020 and cocotb 1.9.x
(cocotb 2.x does not support Verilator 5.020).

`test_drivers` checks 63 firmware assertions (every driver, error paths, two
watchdog resets) plus pin-level checks done by the testbench: alarm period on a
GPIO pin, GPIO pin-to-pin interrupt latency, UART framing, PWM period/duty/dead
time, SPI mode waveforms and EEPROM contents.
