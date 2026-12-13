"""FreeRTOS port measurements: runs sw/rtosbench on the full SoC.

The firmware does the measuring (mcycle / mtime) and prints "@R name value"
lines; this bench collects them into logs/rtosbench_results.txt, checks the
firmware's [PASS]/[FAIL] lines, and independently times the blink pin (GPIO 8)
during the idle tests, so the tick period is verified from outside the chip.
"""
import os
import cocotb
from cocotb.triggers import Edge
from board import Board, now


@cocotb.test(timeout_time=900, timeout_unit="sec")
async def rtosbench(dut):
    b = Board(dut, uart_div=4)
    await b.start()
    log = dut._log
    edges = []

    async def watch_led():
        while True:
            await Edge(dut.gpio_o)
            v = (int(dut.gpio_o.value) >> 8) & 1
            if not edges or edges[-1][0] != v:
                edges.append((v, now()))
    cocotb.start_soon(watch_led())

    await b.wait_line("@START", timeout=2_000_000)
    code = await b.wait_exit(200_000_000)
    res = {}
    for l in b.lines:
        if l.startswith("@R "):
            _, k, v = l.split()
            res[k] = int(v)
    with open(os.path.join(os.path.dirname(__file__), "logs", os.environ.get("RESULTS_NAME", "rtosbench") + "_results.txt"), "w") as f:
        for k, v in res.items():
            f.write(f"{k} {v}\n")
    # Independent check of the blink pin: in each idle run, consecutive toggles
    # must be 10 ticks = 1 000 000 clocks apart (within the wake-up jitter).
    gaps = [edges[i + 1][1] - edges[i][1] for i in range(len(edges) - 1)]
    good = [g for g in gaps if abs(g - 1_000_000) <= 200]
    log.info("blink pin gaps (clocks): %s", gaps)
    fails = [l for l in b.lines if "[FAIL]" in l]
    passes = [l for l in b.lines if "[PASS]" in l]
    log.info("firmware: %d PASS, %d FAIL; bench: blink gaps ok %d of %d; exit code %d",
             len(passes), len(fails), len(good), len(gaps), code)
    assert not fails, f"firmware failures: {fails}"
    assert len(good) >= 15, "blink pin period not 1 000 000 clocks"
    assert code == 0
