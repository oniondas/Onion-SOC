"""Driver benchmarks: runs sw/drvbench on the full SoC, plays the board
(UART decoder and sender at the firmware's rate, SPI slave, I2C EEPROM) and
writes every "#B name value" result to logs/bench.json."""
import json
import os
import cocotb
from cocotb.triggers import ClockCycles, Edge
from board import Board, now, cyc


@cocotb.test(timeout_time=600, timeout_unit="sec")
async def bench(dut):
    b = Board(dut, uart_div=4)
    await b.start()
    res = {}

    async def responder():
        while True:
            line = await b.wait_line("@", timeout=50_000_000)
            f = line.split()
            if f[0] == "@BAUDDIV":
                b.div = int(f[1])
            elif f[0] == "@RX":
                n, div = int(f[1]), int(f[2])
                b.div = div
                await cyc(200)
                await b.uart_send(bytes((i * 7) & 0xFF for i in range(n)))

    cocotb.start_soon(responder())
    # GPIO pin-to-pin latency through the driver is measured by test_drivers.
    code = await b.wait_exit(60_000_000)
    for l in b.lines:
        if l.startswith("#B "):
            _, k, v = l.split()
            res[k] = int(v)
    os.makedirs("logs", exist_ok=True)
    with open("logs/bench.json", "w") as f:
        json.dump(res, f, indent=1, sort_keys=True)
    dut._log.info("%d results, exit %d", len(res), code)
    assert code == 0
    assert "BENCH DONE" in b.lines
