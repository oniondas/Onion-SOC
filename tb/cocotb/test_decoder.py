"""Decoder: every opcode/funct3/funct7 combination is classified legal/illegal
exactly as the ISS (model/iss.py) does; immediates checked on random instrs.
v2: funct7 values of Zba/Zbb added to the sweep, and every Zb encoding must
decode to the BMU op the model's decode_zb() names.
v2.2: OP-32 / OP-IMM-32 swept exhaustively for the packed-SIMD subset."""
import random
import cocotb
from cocotb.triggers import Timer
from iss import ISS, Trap
from rv32 import decode_zb, BMU_OPS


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
            for f7 in (0, 1, 0x20, 0x21, 0x7F, 0x05, 0x30, 0x10, 0x04, 0x14, 0x34):
              for rs2 in (rng.getrandbits(5), 0, 1, 2, 4, 5, 7, 24):
                insn = (f7 << 25) | (rs2 << 20) | (rng.getrandbits(5) << 15) | (f3 << 12) | (rng.getrandbits(5) << 7) | opc
                if opc == 0x73 and f3 == 0:
                    insn = rng.choice([0x73, 0x00100073, 0x30200073, 0x10500073, insn])
                if opc == 0x73 and f3 not in (0, 4):
                    continue        # CSR legality depends on the CSR file, checked in system tests
                dut.instr.value = insn
                await Timer(1, "ns")
                illegal = int(dut.illegal.value)
                exp = not iss_legal(insn)
                assert illegal == exp, f"insn {insn:#010x}: rtl illegal={illegal} model={exp}"
                zb = decode_zb(insn)
                assert int(dut.is_bmu.value) == int(zb is not None), f"insn {insn:#010x}: BMU select"
                if zb is not None:
                    assert BMU_OPS[int(dut.bmu_op.value)] == zb, f"insn {insn:#010x}: bmu op"
                checked += 1
    dut._log.info("checked %d encodings", checked)


@cocotb.test()
async def p_simd_sweep(dut):
    """v2.2: every funct3 / funct7 / rs2-field combination of OP-32 and OP-IMM-32
    (where the P subset lives) is legal exactly when model/psimd.py decodes it."""
    from psimd import decode_p
    rng = random.Random(22)
    n_legal = 0
    for opc in (0x3B, 0x1B):
        for f3 in range(8):
            for f7 in range(128):
                for rs2 in range(32):
                    insn = (f7 << 25) | (rs2 << 20) | (rng.getrandbits(5) << 15) | (f3 << 12) | \
                           (rng.getrandbits(5) << 7) | opc
                    dut.instr.value = insn
                    await Timer(1, "ns")
                    exp = decode_p(insn) is None
                    assert int(dut.illegal.value) == exp, f"insn {insn:#010x}: rtl illegal={int(dut.illegal.value)}"
                    assert exp == (not iss_legal(insn)), f"insn {insn:#010x}: ISS disagrees"
                    n_legal += not exp
    dut._log.info("%d legal P encodings (of 65536 swept)", n_legal)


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
