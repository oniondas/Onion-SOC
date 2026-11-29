"""FIFO vs. Python deque: random push/pop incl. push-when-full and pop-when-empty."""
import random
from collections import deque
import cocotb
from cocotb.triggers import RisingEdge, Timer
from common import start


@cocotb.test()
async def random_ops(dut):
    dut.push.value = 0
    dut.pop.value = 0
    dut.wdata.value = 0
    await start(dut)
    q = deque()
    rng = random.Random(91)
    for _ in range(5000):
        push, pop = rng.random() < 0.5, rng.random() < 0.5
        wd = rng.getrandbits(8)
        dut.push.value, dut.pop.value, dut.wdata.value = int(push), int(pop), wd
        await Timer(1, "ns")
        assert int(dut.empty.value) == (len(q) == 0)
        assert int(dut.full.value) == (len(q) == 16)
        assert int(dut.count.value) == len(q)
        if q:
            assert int(dut.rdata.value) == q[0]
        do_pop = pop and q
        do_push = push and len(q) < 16
        await RisingEdge(dut.clk)
        if do_pop:
            q.popleft()
        if do_push:
            q.append(wd)
