"""Driver-layer system test: runs sw/drvtest on the full SoC and plays the board.

The firmware checks what it can see and prints [PASS]/[FAIL]; this bench checks
the pins independently (UART line contents, SPI bytes on MOSI, the EEPROM's
memory, PWM pulse widths, timer-driven pin period, GPIO interrupt latency) and
fails the test on any firmware [FAIL] line.
"""
import random
import cocotb
from cocotb.triggers import ClockCycles, RisingEdge, Edge, First
from board import Board, now, cyc


@cocotb.test(timeout_time=60, timeout_unit="sec")
async def drivers(dut):
    random.seed(7)
    b = Board(dut, uart_div=4)
    await b.start()
    log = dut._log
    errs = []

    def expect(cond, what):
        log.info("  bench [%s] %s", "PASS" if cond else "FAIL", what)
        if not cond:
            errs.append(what)

    await b.wait_line("@IRQ")

    # ---- timer: periodic alarm toggles GPIO 9 every 2000 clocks
    await b.wait_line("@TIMER_PERIODIC")
    edges = await b.pulses(dut.gpio_o, 5, timeout=20_000)
    gaps = [edges[i + 1][1] - edges[i][1] for i in range(len(edges) - 1)]
    # The first gap is shorter: the first interrupt also pays I-cache misses on the
    # handler. After that the deadline is re-armed as deadline + period, so the
    # pin period has a few clocks of jitter (which instruction the interrupt
    # lands on) but no drift: consecutive gaps must average exactly 2000.
    g = gaps[1:]
    expect(len(g) >= 3 and all(abs(x - 2000) <= 4 for x in g) and abs(sum(g) - 2000 * len(g)) <= 4,
           f"periodic alarm pin period 2000 clocks, no drift {gaps}")

    # ---- GPIO
    await b.wait_line("@GPIO_IN")
    dut.gpio_drv.value = 0xA0
    await b.wait_line("@GPIO_IRQ")
    lat = []
    for k in range(3):
        await cyc(300)
        dut.gpio_drv.value = 0xA0 | 0x10          # rising edge on pin 4
        t0 = now()
        while not (int(dut.gpio_o.value) >> 8) & 1:
            await Edge(dut.gpio_o)
        lat.append(now() - t0)
        await cyc(50)
        dut.gpio_drv.value = 0xA0
        await cyc(400)
    log.info("  GPIO pin-in -> pin-out latency through the driver: %s clocks", lat)
    expect(all(20 < x < 200 for x in lat), f"GPIO edge-to-response latency {lat}")
    b.gpio_latency = lat

    # ---- UART
    await b.wait_line("@UART_POLL_TX")
    msg = b"polled hello from the UART driver"
    got, _ = await b.uart_collect(len(msg))
    expect(bytes(got) == msg, "polled TX: line carries the message")

    await b.wait_line("@UART_POLL_RX")
    await b.uart_send(bytes(range(64)))

    await b.wait_line("@UART_IRQ_RX")
    data = bytes((i * 37 + 11) & 0xFF for i in range(200))
    await b.uart_send(data)
    await b.wait_line("@UART_IRQ_TX")
    got, ts = await b.uart_collect(200)
    expect(bytes(got) == data, "IRQ TX: 200-byte echo equals what was sent")
    span = ts[-1] - ts[0]
    log.info("  IRQ TX: 200 bytes in %d clocks, line time %d -> %.1f %% of line rate",
             span, 199 * 50, 100.0 * 199 * 50 / span)

    await b.wait_line("@UART_DMA_TX")
    got, ts = await b.uart_collect(100)
    expect(bytes(got) == bytes(255 - i for i in range(100)), "DMA-fed TX: 100 bytes on the line")
    span = ts[-1] - ts[0]
    log.info("  DMA TX: 100 bytes in %d clocks -> %.1f %% of line rate", span, 100.0 * 99 * 50 / span)

    # ---- SPI: 8 polled runs (modes 0-3, MSB/LSB) + 1 async
    tx = [0x9F, 0x01, 0x80, 0x55, 0xAA, 0x3C, 0x00, 0xFF]
    for run in range(9):
        line = await b.wait_line("@SPI ")
        m, lsb = (int(x) for x in line.split()[1:3])
        b.spi_mode = (m, lsb)
        k = len(b.spi_rx)
        t_end = now() + 100_000
        while len(b.spi_rx) < k + 8 and now() < t_end:
            await cyc(100)
        expect(b.spi_rx[k:k + 8] == tx, f"SPI mode {m} {'LSB' if lsb else 'MSB'}: slave saw the master's bytes")

    # ---- I2C: the EEPROM model's memory must hold the page
    await b.wait_line("@I2C")
    await b.wait_line("@PWM edge")
    expect(b.eeprom[0x40:0x48] == [0xDE, 0xAD, 0xBE, 0xEF, 0x01, 0x23, 0x45, 0x67], "I2C: EEPROM memory holds the page")
    expect(("A", 0x23 << 1, False) in b.i2c_log, "I2C: absent address seen on the bus and not acked")

    # ---- PWM edge-aligned, complementary: period 100, 30 % high, dead time 3
    hp = await b.pulses(dut.pwm0_p, 12, timeout=5000)
    hi = [hp[i + 1][1] - hp[i][1] for i in range(1, len(hp) - 1) if hp[i][0] == 1]
    per = [hp[i + 2][1] - hp[i][1] for i in range(1, len(hp) - 2, 2)]
    log.info("  PWM ch0 high widths %s, periods %s", hi, per)
    expect(set(per) == {100}, f"PWM edge period 100 clocks {per}")
    expect(set(hi) == {27}, f"PWM ch0 high 30 - 3 (dead time) = 27 clocks {hi}")
    line = await b.wait_line("@PWM center")
    hp = await b.pulses(dut.pwm1_p, 10, timeout=3000)
    hi = [hp[i + 1][1] - hp[i][1] for i in range(1, len(hp) - 1) if hp[i][0] == 1]
    per = [hp[i + 2][1] - hp[i][1] for i in range(1, len(hp) - 2, 2)]
    log.info("  PWM ch1 center: high widths %s, periods %s", hi, per)
    expect(set(per) == {200} and set(hi) == {50}, f"PWM center period 200, high 50 {per} {hi}")

    # ---- the rest is firmware-checked; wait for the end (two watchdog resets)
    code = await b.wait_exit(3_000_000)
    fails = [l for l in b.lines if "[FAIL]" in l]
    passes = [l for l in b.lines if "[PASS]" in l]
    log.info("firmware: %d PASS, %d FAIL; bench: %d errors; exit code %d", len(passes), len(fails), len(errs), code)
    expect(any(l.startswith("  rebooted: cause TIMEOUT") for l in b.lines), "watchdog TIMEOUT reboot seen")
    expect(not b.uart_errors, f"no UART framing errors {b.uart_errors[:3]}")
    assert not fails, f"firmware failures: {fails}"
    assert not errs, f"bench failures: {errs}"
    assert code == 0
