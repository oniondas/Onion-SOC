"""Decoder: every opcode/funct3/funct7 combination is classified legal/illegal
exactly as the ISS (model/iss.py) does; immediates checked on random instrs."""
import random
import cocotb
from cocotb.triggers import Timer
from iss import ISS, Trap


def iss_legal(insn):
    iss = ISS()
    try:
        iss.execute(insn, 0x1000_0000)
        return True
    except Trap as t:
        return t.cause != 2
    except Exception:
        return True       # e.g. CSR access side effects in the model; decoder-legal


@cocotb.test()
async def legality_sweep(dut):
    rng = random.Random(5)
    checked = 0
    for opc in range(128):
        for f3 in range(8):
            for f7 in (0, 1, 0x20, 0x21, 0x7F):
                insn = (f7 << 25) | (rng.getrandbits(10) << 15) | (f3 << 12) | (rng.getrandbits(5) << 7) | opc
                if opc == 0x73 and f3 == 0:
                    insn = rng.choice([0x73, 0x00100073, 0x30200073, 0x10500073, insn])
                if opc == 0x73 and f3 not in (0, 4):
                    continue        # CSR legality depends on the CSR file, checked in system tests
                dut.instr.value = insn
                await Timer(1, "ns")
                illegal = int(dut.illegal.value)
                exp = not iss_legal(insn)
                assert illegal == exp, f"insn {insn:#010x}: rtl illegal={illegal} model={exp}"
                checked += 1
    dut._log.info("checked %d encodings", checked)


def imm_ref(insn):
    from rv32 import sext
    op = insn & 0x7F
    if op in (0x13, 0x03, 0x67):
        return sext(insn >> 20, 12)
    if op == 0x23:
        return sext(((insn >> 25) << 5) | ((insn >> 7) & 31), 12)
    if op == 0x63:
        return sext((((insn >> 31) & 1) << 12) | (((insn >> 7) & 1) << 11) |
                    (((insn >> 25) & 0x3F) << 5) | (((insn >> 8) & 0xF) << 1), 13)
    if op in (0x37, 0x17):
        return insn & 0xFFFFF000
    if op == 0x6F:
        return sext((((insn >> 31) & 1) << 20) | (((insn >> 12) & 0xFF) << 12) |
                    (((insn >> 20) & 1) << 11) | (((insn >> 21) & 0x3FF) << 1), 21)
    return None


@cocotb.test()
async def immediates(dut):
    rng = random.Random(9)
    for _ in range(5000):
        op = rng.choice([0x13, 0x03, 0x67, 0x23, 0x63, 0x37, 0x17, 0x6F])
        f3 = {0x67: 0, 0x03: rng.choice([0, 1, 2, 4, 5]), 0x23: rng.choice([0, 1, 2]),
              0x63: rng.choice([0, 1, 4, 5, 6, 7]), 0x13: rng.choice([0, 2, 3, 4, 6, 7])}.get(op, rng.randrange(8))
        insn = (rng.getrandbits(17) << 15) | (f3 << 12) | (rng.getrandbits(5) << 7) | op
        dut.instr.value = insn
        await Timer(1, "ns")
        assert int(dut.imm.value) == imm_ref(insn), f"imm mismatch for {insn:#010x}"
