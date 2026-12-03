#!/usr/bin/env python3
"""Generate sw/tests/onion/simd.S: the v2.2 packed-SIMD directed test.

Why generated: 37 instructions x several operand classes is too many expected
values to work out by hand, and hand-typed constants are where such tests go
wrong. The expected values come from model/psimd.py; the test is then run on
the RTL and its retirement trace is compared against the ISS line by line, so a
wrong expected value cannot hide a wrong RTL result (both would have to agree
with the model and with each other).

GCC 13 has no P-extension mnemonics, so every SIMD instruction is a .word with
its mnemonic in a comment (encoders in model/psimd.py).

Sections:
  1  every instruction on corner and random operands (rd pre-loaded with junk,
     so the non-accumulating forms are seen to ignore it)
  2  pipeline hazards the SIMD unit adds:
       back-to-back accumulation into one register (rd forwarded from MEM)
       accumulator forwarded from WB, and read from the register file
       load -> accumulator (load-use on the new third read port)
       load -> rs1 of a dot product
       dot product -> ALU / store / another dot product / MULH (as with MUL)
       MUL -> dot product accumulator
       rd = rs1 = rs2 aliasing, rd = x0 (no write), accumulator x0
  3  P-shaped encodings outside the subset trap as illegal instructions
Usage: gen_simd.py > simd.S"""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../model"))
from psimd import decode_p, p_exec, enc_r, enc_i, ALL_R, ALL_I  # noqa: E402

A1, A2, A3, T2 = 11, 12, 13, 7      # a1 a2 a3 t2
rng = random.Random(2202)
out = []
emit = out.append


def word(nm, insn):
    emit(f"    .word {insn:#010x}             # {nm}")


def li(r, v):
    emit(f"    li   {r}, {v:#x}")


def check(reg, v):
    li("t2", v)
    emit(f"    bne  {reg}, t2, fail")
    emit("    NEXT")


def mac_name(nm):
    return nm.startswith("PM")


CORN = [0x00000000, 0xFFFFFFFF, 0x80808080, 0x7F7F7F7F, 0x80007FFF, 0x7FFF8000, 0x01FF7F80, 0x12345678]

# ---------------------------------------------------------------- section 1
emit("    # ---- 1: every instruction, corner and random operands")
for nm in ALL_R:
    d = decode_p(enc_r(nm, A3, A1, A2))
    pairs = [(rng.choice(CORN), rng.choice(CORN)) for _ in range(3)] + \
            [(rng.getrandbits(32), rng.getrandbits(32)) for _ in range(3)]
    for a, b in pairs:
        c = rng.getrandbits(32)
        li("a1", a); li("a2", b); li("a3", c)
        word(nm + " a3, a1, a2", enc_r(nm, A3, A1, A2))
        check("a3", p_exec(d, a, b, c))
for nm in ALL_I:
    shs = [0] if nm == "PSEXT.H.B" else ([0, 1, 7, rng.randrange(8)] if nm.endswith(".B") else [0, 1, 15, rng.randrange(16)])
    for sh in shs:
        d = decode_p(enc_i(nm, A3, A1, sh))
        for a in (rng.choice(CORN), rng.getrandbits(32)):
            li("a1", a)
            word(f"{nm} a3, a1, {sh}", enc_i(nm, A3, A1, sh))
            check("a3", p_exec(d, a, 0, 0))

# ---------------------------------------------------------------- section 2
emit("    # ---- 2: hazards. Run twice: on the first pass I-cache misses leave gaps")
emit("    # between instructions that hide most hazards; the second pass runs from")
emit("    # a warm I-cache, back to back.")
emit("    li   s4, 2")
emit("hazards:")
dotA = decode_p(enc_r("PM4ADDA.B", A3, A1, A2))
dotHA = decode_p(enc_r("PM2ADDASU.H", A3, A1, A2))
x = [rng.getrandbits(32) for _ in range(8)]

emit("    # back-to-back accumulation: four PM4ADDA.B into a3, one per cycle")
li("a1", x[0]); li("a2", x[1]); li("a3", 5)
acc = 5
for k in range(4):
    word("PM4ADDA.B a3, a1, a2", enc_r("PM4ADDA.B", A3, A1, A2))
    acc = p_exec(dotA, x[0], x[1], acc)
check("a3", acc)

emit("    # accumulator from WB (one instruction between) and from the register file (two)")
li("a3", 7)
acc = 7
word("PM4ADDA.B a3, a1, a2", enc_r("PM4ADDA.B", A3, A1, A2)); acc = p_exec(dotA, x[0], x[1], acc)
emit("    nop")
word("PM4ADDA.B a3, a1, a2", enc_r("PM4ADDA.B", A3, A1, A2)); acc = p_exec(dotA, x[0], x[1], acc)
emit("    nop")
emit("    nop")
emit("    nop")
word("PM4ADDA.B a3, a1, a2", enc_r("PM4ADDA.B", A3, A1, A2)); acc = p_exec(dotA, x[0], x[1], acc)
check("a3", acc)

emit("    # load -> accumulator, load -> rs1")
emit("    la   s1, sdata")
emit("    lw   t0, 0(s1)            # warm the line: the loads below must hit")
emit("    nop")
emit("    nop")
emit("    lw   a3, 0(s1)")
word("PM2ADDASU.H a3, a1, a2", enc_r("PM2ADDASU.H", A3, A1, A2))
check("a3", p_exec(dotHA, x[0], x[1], 0x13579BDF))
emit("    lw   a1, 4(s1)")
word("PM4ADDA.B a3, a1, a2", enc_r("PM4ADDA.B", A3, A1, A2))
acc = p_exec(dotA, 0x80FF017F, x[1], p_exec(dotHA, x[0], x[1], 0x13579BDF))
check("a3", acc)

emit("    # dot product -> ALU, -> store, -> rs2 of the next dot product, -> MULH")
li("a1", x[2]); li("a2", x[3]); li("a3", 0)
d0 = p_exec(decode_p(enc_r("PM4ADD.B", 13, 11, 12)), x[2], x[3], 0)
word("PM4ADD.B a3, a1, a2", enc_r("PM4ADD.B", A3, A1, A2))
emit("    addi a4, a3, 3")
check("a4", (d0 + 3) & 0xFFFFFFFF)
word("PM4ADD.B a3, a1, a2", enc_r("PM4ADD.B", A3, A1, A2))
emit("    sw   a3, 8(s1)")
emit("    lw   a4, 8(s1)")
check("a4", d0)
word("PM4ADD.B a3, a1, a2", enc_r("PM4ADD.B", A3, A1, A2))
word("PM4ADDU.B a4, a1, a3", enc_r("PM4ADDU.B", 14, A1, A3))
check("a4", p_exec(decode_p(enc_r("PM4ADDU.B", 14, 11, 13)), x[2], d0, 0))
word("PM4ADD.B a3, a1, a2", enc_r("PM4ADD.B", A3, A1, A2))
emit("    mulh a4, a3, a1")
check("a4", ((d0 - (1 << 32) if d0 >> 31 else d0) * (x[2] - (1 << 32) if x[2] >> 31 else x[2]) >> 32) & 0xFFFFFFFF)

emit("    # MUL -> accumulator; lane op -> lane op")
li("a1", x[4]); li("a2", x[5])
emit("    mul  a3, a1, a2")
word("PM4ADDA.B a3, a1, a2", enc_r("PM4ADDA.B", A3, A1, A2))
check("a3", p_exec(dotA, x[4], x[5], (x[4] * x[5]) & 0xFFFFFFFF))
pa, ps = decode_p(enc_r("PSADD.B", 1, 1, 1)), decode_p(enc_r("PMAX.H", 1, 1, 1))
word("PSADD.B a3, a1, a2", enc_r("PSADD.B", A3, A1, A2))
word("PMAX.H a3, a3, a1", enc_r("PMAX.H", A3, A3, A1))
word("PSRAI.B a3, a3, 3", enc_i("PSRAI.B", A3, A3, 3))
r = p_exec(pa, x[4], x[5], 0)
r = p_exec(ps, r, x[4], 0)
r = p_exec(decode_p(enc_i("PSRAI.B", 1, 1, 3)), r, 0, 0)
check("a3", r)

emit("    # aliasing: rd = rs1 = rs2 with accumulate; rd = x0; accumulator x0 is 0")
li("a3", x[6])
word("PM2ADDA.H a3, a3, a3", enc_r("PM2ADDA.H", A3, A3, A3))
check("a3", p_exec(decode_p(enc_r("PM2ADDA.H", 1, 1, 1)), x[6], x[6], x[6]))
word("PM4ADDA.B x0, a1, a2", enc_r("PM4ADDA.B", 0, A1, A2))
emit("    mv   a4, x0")
check("a4", 0)
word("PADD.B x0, a1, a2", enc_r("PADD.B", 0, A1, A2))
emit("    bnez x0, fail")
emit("    addi s4, s4, -1")
emit("    bnez s4, hazards")

# ---------------------------------------------------------------- section 3
emit("    # ---- 3: P-shaped encodings outside the subset are illegal (trap, skip)")
emit("    li   s0, 0")
bad = [
    enc_r("PADD.B", A3, A1, A2) & ~(3 << 25) | (1 << 25),      # w = 01 (.W, RV64 only)
    enc_r("PADD.B", A3, A1, A2) | (1 << 27),                   # f = 0001 under func3 000
    enc_r("PM4ADD.B", A3, A1, A2) & ~(0xF << 27) | (0b1000 << 27),   # MAC f[3:1] = 100
    enc_r("PMIN.B", A3, A1, A2) & ~(0xF << 27),                # f = 0000 under func3 110
    enc_i("PSLLI.B", A3, A1, 1) & ~(0x7F << 20) | (0b0000001 << 20),  # no width marker
    enc_i("PSLLI.B", A3, A1, 1) | (1 << 27),                   # bit 27 set
    enc_i("PSRLI.B", A3, A1, 1) & ~(7 << 28) | (0b010 << 28),  # f = 010 under func3 100
]
for w in bad:
    assert decode_p(w) is None, hex(w)
    word("illegal", w)
emit(f"    li   t2, {len(bad)}")
emit("    bne  s0, t2, fail")
emit("    li   t2, 2")
emit("    bne  s3, t2, fail")
emit("    NEXT")

HEAD = """# simd.S -- OnionSoC v2.2 directed test of the packed-SIMD subset (P draft 020).
# GENERATED by gen_simd.py (expected values from model/psimd.py); do not edit.
# Self-checking (gp = check number, EXIT code = failing check) and trace-compared
# against model/iss.py like the riscv-tests. See gen_simd.py for what each
# section covers and why.

    .equ SIM, 0x2000F000
    .macro NEXT
    addi gp, gp, 1
    .endm

    .section .text.init
    .globl _start
_start:
    la   t0, trap
    csrw mtvec, t0
    li   gp, 1
    li   s0, 0
"""
TAIL = """    j    pass

trap:                           # count, record cause, skip the instruction
    addi s0, s0, 1
    csrr s3, mcause
    csrr t0, mepc
    addi t0, t0, 4
    csrw mepc, t0
    mret

pass:
    li   t0, SIM
    li   t1, 1
    sw   t1, 0(t0)
1:  j    1b

fail:
    slli t1, gp, 1
    ori  t1, t1, 1
    li   t0, SIM
    sw   t1, 0(t0)
1:  j    1b

    .data
    .align 4
sdata:
    .word 0x13579BDF
    .word 0x80FF017F
    .word 0
"""
print(HEAD + "\n".join(out) + "\n" + TAIL, end="")
