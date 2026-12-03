"""Packed-SIMD unit (rtl/core/simd.sv) vs. the golden model model/psimd.py.
  * lanes8_exhaustive: every (x, z) byte pair for every 8-bit lane op, four pairs
    per evaluation (lane i takes the x = i mod 4 quarter), so all 65 536 pairs are
    checked; shifts: every byte with every amount 0..7
  * dot8_exhaustive: every byte pair as a lane product, in all three signedness
    modes, with and without the accumulator
  * h16_random: 16-bit lane ops, shifts and PM2ADD on corners plus 30 000 random
    operands; PSEXT.H.B
The dot product is checked as mac_s + mac_c (mod 2^32), which is what MEM adds."""
import random
import cocotb
from cocotb.triggers import Timer
from psimd import p_exec

OPS = ["ADD", "SUB", "SADD", "SSUB", "SADDU", "MIN", "MAX", "MINU", "MAXU", "SLL", "SRL", "SRA", "SEXTB"]
LANE = OPS[:9]
SUS = [(1, 1), (0, 0), (1, 0)]
CORN16 = [0, 1, 0x7FFF, 0x8000, 0xFFFF, 0x7FFE, 0x8001, 0x00FF, 0xFF00, 0x0080, 0x1234]


async def lane(dut, op, b8, a, b, sh=0):
    dut.op.value = OPS.index(op)
    dut.bmode.value = int(b8)
    dut.su.value, dut.acc.value, dut.c.value = 3, 0, 0
    dut.a.value, dut.b.value = a, (sh if op in ("SLL", "SRL", "SRA") else b)
    await Timer(1, "ns")
    exp = p_exec(dict(op=op, b=b8, shamt=sh), a, b, 0)
    got = int(dut.y.value)
    assert got == exp, f"{op}.{'B' if b8 else 'H'} a={a:#010x} b={b:#010x} sh={sh}: rtl={got:#x} model={exp:#x}"


async def dot(dut, b8, su, acc, a, b, c):
    dut.op.value = 0
    dut.bmode.value = int(b8)
    dut.su.value = su[0] << 1 | su[1]
    dut.acc.value = int(acc)
    dut.a.value, dut.b.value, dut.c.value = a, b, c
    await Timer(1, "ns")
    exp = p_exec(dict(op="DOT", b=b8, su=su, acc=acc), a, b, c)
    got = (int(dut.mac_s.value) + int(dut.mac_c.value)) & 0xFFFF_FFFF
    assert got == exp, f"dot{'B' if b8 else 'H'} su={su} acc={acc} {a:#x},{b:#x},{c:#x}: rtl={got:#x} model={exp:#x}"


@cocotb.test()
async def lanes8_exhaustive(dut):
    for op in LANE:
        for z in range(256):
            for x in range(0, 256, 4):          # 4 lanes per evaluation
                a = b = 0
                for i in range(4):
                    a |= (x + i) << (8 * i)
                    b |= ((z + 37 * i) & 0xFF) << (8 * i)
                await lane(dut, op, True, a, b)
    for op in ("SLL", "SRL", "SRA"):
        for sh in range(8):
            for x in range(0, 256, 4):
                a = (x) | (x + 1) << 8 | (x + 2) << 16 | (x + 3) << 24
                await lane(dut, op, True, a, 0, sh)


@cocotb.test()
async def dot8_exhaustive(dut):
    rng = random.Random(22)
    for su in SUS:
        for z in range(256):
            for x in range(0, 256, 4):
                a = b = 0
                for i in range(4):
                    a |= (x + i) << (8 * i)
                    b |= ((z + 91 * i) & 0xFF) << (8 * i)
                await dot(dut, True, su, False, a, b, 0)
        for _ in range(2000):
            await dot(dut, True, su, True, rng.getrandbits(32), rng.getrandbits(32), rng.getrandbits(32))
        # extremes: all lanes at the most negative / largest values, accumulator near wrap
        for a in (0x80808080, 0x7F7F7F7F, 0xFFFFFFFF, 0):
            for b in (0x80808080, 0x7F7F7F7F, 0xFFFFFFFF, 0):
                for c in (0, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF):
                    await dot(dut, True, su, True, a, b, c)


@cocotb.test()
async def h16_random(dut):
    rng = random.Random(16)
    corners = [lo | hi << 16 for lo in CORN16 for hi in CORN16[::3]]
    for op in LANE:
        for a in corners:
            for b in corners[::2]:
                await lane(dut, op, False, a, b)
        for _ in range(2000):
            await lane(dut, op, False, rng.getrandbits(32), rng.getrandbits(32))
    for op in ("SLL", "SRL", "SRA"):
        for sh in range(16):
            for a in corners[::4]:
                await lane(dut, op, False, a, 0, sh)
            for _ in range(200):
                await lane(dut, op, False, rng.getrandbits(32), 0, sh)
    for a in corners + [rng.getrandbits(32) for _ in range(2000)]:
        await lane(dut, "SEXTB", False, a, 0)
    for su in SUS:
        for acc in (False, True):
            for a in corners[::3]:
                for b in corners[::3]:
                    await dot(dut, False, su, acc, a, b, 0xFFFF_FFF0)
            for _ in range(3000):
                await dot(dut, False, su, acc, rng.getrandbits(32), rng.getrandbits(32), rng.getrandbits(32))
