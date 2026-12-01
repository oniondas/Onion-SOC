"""Zba/Zbb unit (rtl/core/bmu.sv) vs. rv32.bmu: every op on corner operands
(0, 1, -1, sign bits, byte patterns, all shift amounts) and 20 000 random pairs.
lt/ltu are driven the way the core's branch comparator computes them."""
import random
import cocotb
from cocotb.triggers import Timer
from rv32 import bmu, BMU_OPS, s32

CORNERS = [0, 1, 0xFFFF_FFFF, 0x8000_0000, 0x7FFF_FFFF, 0x0000_0080, 0x0000_8000, 0x00FF_0000,
           0x1234_5678, 0xF0F0_0F0F, 0x0001_0000, 31, 32, 33]


async def check(dut, op, a, b):
    dut.op.value = BMU_OPS.index(op)
    dut.a.value, dut.b.value = a, b
    dut.lt.value = int(s32(a) < s32(b))
    dut.ltu.value = int(a < b)
    await Timer(1, "ns")
    got, exp = int(dut.y.value), bmu(op, a, b)
    assert got == exp, f"{op} {a:#x},{b:#x}: rtl={got:#x} model={exp:#x}"


@cocotb.test()
async def corners_and_random(dut):
    for op in BMU_OPS:
        for a in CORNERS:
            for b in CORNERS + list(range(32)):
                await check(dut, op, a, b)
    rng = random.Random(9)
    for _ in range(20000):
        await check(dut, rng.choice(BMU_OPS), rng.getrandbits(32), rng.getrandbits(32))
