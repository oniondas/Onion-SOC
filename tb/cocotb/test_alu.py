"""ALU vs. golden model rv32.alu: corner values × all ops + 20k random vectors."""
import random
import cocotb
from cocotb.triggers import Timer
from rv32 import alu, ALU_OPS

CORNERS = [0, 1, 2, 31, 32, 0x7FFF_FFFF, 0x8000_0000, 0xFFFF_FFFF, 0xFFFF_FFFE, 0x5555_5555, 0xAAAA_AAAA]


async def check(dut, op, a, b):
    dut.op.value = ALU_OPS.index(op)
    dut.a.value = a
    dut.b.value = b
    await Timer(1, "ns")
    got = int(dut.y.value)
    exp = alu(op, a, b)
    assert got == exp, f"{op} a={a:#x} b={b:#x}: rtl={got:#x} model={exp:#x}"


@cocotb.test()
async def corners(dut):
    for op in ALU_OPS:
        for a in CORNERS:
            for b in CORNERS:
                await check(dut, op, a, b)


@cocotb.test()
async def random_vectors(dut):
    rng = random.Random(1)
    for _ in range(20000):
        await check(dut, rng.choice(ALU_OPS), rng.getrandbits(32), rng.getrandbits(32))
