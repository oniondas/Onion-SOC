"""FreeRTOS demo on the full SoC: plays the user at the UART shell, the I2C
temperature sensor, and the button, and checks the pins from outside the chip.

  * shell     : types commands over UART RX, checks the replies on UART TX
  * sensor    : the I2C target at 0x50 (board.py's EEPROM model) holds the
                "temperature" in registers 0x10..0x11; the bench changes it and
                checks the alarm LED (GPIO 10) follows, with hysteresis
  * blink     : "led 5" must make GPIO 8 toggle every 5 ms = 500 000 clocks
  * button    : rising edges on GPIO 4; GPIO 9 must answer. The edge-to-edge
                time is the interrupt-to-task latency seen at the pins.
Results go to logs/rtosdemo_results.txt.
"""
import os
import cocotb
from cocotb.triggers import Edge
from board import Board, now, cyc

TICK = 100_000          # clocks per 1 ms tick at 100 MHz


@cocotb.test(timeout_time=900, timeout_unit="sec")
async def rtosdemo(dut):
    b = Board(dut, uart_div=4)
    await b.start()
    log = dut._log
    errs, res = [], {}

    def expect(cond, what):
        log.info("  bench [%s] %s", "PASS" if cond else "FAIL", what)
        if not cond:
            errs.append(what)

    def set_temp(v):
        b.eeprom[0x10] = (v >> 8) & 0xFF
        b.eeprom[0x11] = v & 0xFF

    async def shell(cmd, timeout=3_000_000):
        k = len(b.uart_rx)
        await b.uart_send((cmd + "\r").encode())
        t_end = now() + timeout
        while True:
            txt = bytes(x for _, x in b.uart_rx[k:]).decode("latin-1")
            if txt.endswith("\r\n> "):
                out = txt[:-4]
                log.info("  shell> %s\n%s", cmd, out)
                return out
            assert now() < t_end, f"no prompt after {cmd!r}: {txt!r}"
            await cyc(2000)

    async def pin_edges(bit, n, timeout):
        out, t_end = [], now() + timeout
        last = (int(dut.gpio_o.value) >> bit) & 1
        while len(out) < n and now() < t_end:
            await Edge(dut.gpio_o)
            v = (int(dut.gpio_o.value) >> bit) & 1
            if v != last:
                out.append(now())
                last = v
        return out

    set_temp(2500)
    await b.wait_line("@READY", timeout=3_000_000)
    k = len(b.uart_rx)
    while not bytes(x for _, x in b.uart_rx[k:]).endswith(b"> "):
        await cyc(5000)

    out = await shell("help")
    expect("commands:" in out and "ps" in out, "shell answers help")

    # --- sensor + monitor: the alarm LED follows the temperature (20 ms poll)
    await cyc(25 * TICK)
    out = await shell("sensor")
    expect("temp=2500" in out and "errors=0" in out, "sensor task read 2500 over I2C")
    expect(not (int(dut.gpio_o.value) >> 10) & 1, "alarm LED off at 2500")
    set_temp(3600)
    t0 = now()
    while not (int(dut.gpio_o.value) >> 10) & 1:
        assert now() - t0 < 60 * TICK, "alarm LED never came on"
        await cyc(1000)
    res["alarm_on_after_ms"] = (now() - t0) // TICK
    expect(True, f"alarm LED on {res['alarm_on_after_ms']} ms after the sensor passed 3500")
    set_temp(3450)                  # inside the hysteresis band: must stay on
    await cyc(45 * TICK)
    expect((int(dut.gpio_o.value) >> 10) & 1, "alarm stays on at 3450 (hysteresis)")
    set_temp(3300)
    await cyc(45 * TICK)
    expect(not (int(dut.gpio_o.value) >> 10) & 1, "alarm off at 3300")

    # --- blink period through the shell
    out = await shell("led 5")
    expect("led period 5 ms" in out, "led command accepted")
    await cyc(12 * TICK)
    e = await pin_edges(8, 7, 60 * TICK)
    gaps = [e[i + 1] - e[i] for i in range(len(e) - 1)]
    log.info("  LED gaps %s", gaps)
    # blink is the lowest-priority task: on ticks where the DMA task (every 10 ms)
    # or the sensor task (every 20 ms) also wakes, blink runs after them, so single
    # periods jitter by their run time. vTaskDelayUntil keeps the deadlines on the
    # tick grid, so the jitter never accumulates: the mean period is exact.
    mean = (e[-1] - e[0]) / (len(e) - 1) if len(e) > 1 else 0
    expect(len(gaps) >= 5 and abs(mean - 5 * TICK) <= 300, f"LED mean period 5 ms, no drift (mean {mean:.0f}) {gaps}")
    expect(all(abs(g - 5 * TICK) <= 30_000 for g in gaps), "LED single-period jitter below 0.3 ms")
    res["led_period_mean_clocks"] = int(mean)
    res["led_jitter_max_clocks"] = max(abs(g - 5 * TICK) for g in gaps) if gaps else -1

    # --- button: GPIO 4 rising edge -> GPIO 9 rising edge
    lat = []
    for i in range(6):
        await cyc(3 * TICK + 12_345 * i)       # land at different points in the tick
        dut.gpio_drv.value = 1 << 4
        t0 = now()
        while not (int(dut.gpio_o.value) >> 9) & 1:
            assert now() - t0 < 200_000, "button task never answered"
            await Edge(dut.gpio_o)
        lat.append(now() - t0)
        await cyc(200)
        dut.gpio_drv.value = 0
    log.info("  GPIO 4 -> GPIO 9 latency (clocks): %s", lat)
    res["button_latency_min"], res["button_latency_max"] = min(lat), max(lat)
    res["button_latency_avg"] = sum(lat) // len(lat)
    expect(max(lat) < 3000, f"interrupt-to-task latency at the pins {lat}")

    # --- the rest of the shell
    out = await shell("ps")
    for name in ("button", "sensor", "monitor", "dma", "shell", "blink", "IDLE"):
        expect(name in out, f"ps lists {name}")
    out = await shell("dma")
    try:
        ok = int(out.split("ok=")[1].split()[0]); bad = int(out.split("bad=")[1].split()[0])
    except (IndexError, ValueError):
        ok, bad = 0, -1
    expect(ok > 10 and bad == 0, f"DMA task copies verified (ok={ok} bad={bad})")
    res["dma_ok"] = ok
    out = await shell("mem")
    expect("heap total=" in out, "mem command")
    try:
        res["heap_min_free"] = int(out.split("min_free=")[1].split()[0])
    except (IndexError, ValueError):
        pass
    out = await shell("stats")
    for kv in out.split():
        if "=" in kv:
            kk, vv = kv.split("=")
            if vv.isdigit():
                res["stats_" + kk] = int(vv)
    out = await shell("bogus")
    expect("unknown: bogus" in out, "unknown command reported")

    k = len(b.uart_rx)
    await b.uart_send(b"exit\r")
    code = await b.wait_exit(3_000_000)
    with open(os.path.join(os.path.dirname(__file__), "logs", os.environ.get("RESULTS_NAME", "rtosdemo") + "_results.txt"), "w") as f:
        for kk, vv in res.items():
            f.write(f"{kk} {vv}\n")
    log.info("results: %s", res)
    expect(not b.uart_errors, f"no UART framing errors {b.uart_errors[:3]}")
    log.info("firmware: 0 FAIL; bench: %d errors; exit code %d", len(errs), code)
    assert not errs, f"bench failures: {errs}"
    assert code == 0
