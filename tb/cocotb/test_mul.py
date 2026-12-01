"""Pipelined multiplier (rtl/core/mul.sv) vs. rv32.mdu: all four MUL ops on RISC-V
corner operands and 20 000 random pairs. The core-level behaviour (product carried
in EX/MEM, selected in MEM, load-use style interlock) is covered by rv32um in
lockstep with the ISS and by the pipeline-hazard firmware tests."""
import random
import cocotb
from cocotb.triggers import Timer
from rv32 import mdu, MDU_OPS

MUL_OPS = ["MUL", "MULH", "MULHSU", "MULHU"]
CORNERS = [0, 1, 0xFFFF_FFFF, 0x8000_0000, 0x7FFF_FFFF, 2, 3, 0xFFFF_FFFE, 12345, 0xDEAD_BEEF]


async def check(dut, op, a, b):
    dut.op.value = MDU_OPS.index(op)
    dut.a.value, dut.b.value = a, b
    await Timer(1, "ns")
    p = int(dut.product.value)
    got = (p >> 32) if int(dut.want_hi.value) else (p & 0xFFFF_FFFF)
    exp = mdu(op, a, b)
    assert got == exp, f"{op} {a:#x},{b:#x}: rtl={got:#x} model={exp:#x}"


@cocotb.test()
async def corners_and_random(dut):
    for op in MUL_OPS:
        for a in CORNERS:
            for b in CORNERS:
                await check(dut, op, a, b)
    rng = random.Random(5)
    for _ in range(20000):
        await check(dut, rng.choice(MUL_OPS), rng.getrandbits(32), rng.getrandbits(32))
