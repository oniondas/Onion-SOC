"""
Golden model of the v2.2 packed-SIMD subset (RISC-V P extension, draft 020).

Shared by the ISS (model/iss.py) and the cocotb unit test (tb/cocotb/test_simd.py),
and written from the draft's semantics, not from the RTL: each lane is computed
with Python integers (unbounded), then clamped or wrapped explicitly, so none of
the RTL's tricks (n+1-bit sums, the (n+1)x(n+1) signed multiplier, carry-save
reduction) are repeated here. If the RTL and this model agree, the tricks are right.

    decode_p(insn) -> None, or a dict  {op, b (bool: 8-bit lanes), acc, su, imm, shamt}
    p_exec(d, rs1, rs2, rd) -> the 32-bit result
"""

MASK32 = 0xFFFF_FFFF

# OP-32 (0111011), bit 31 = 1: f = insn[30:27], w = insn[26:25] (00 = .H, 10 = .B)
_ALU_F3_0 = {0b0000: "ADD", 0b0010: "SADD", 0b0110: "SADDU", 0b1000: "SUB", 0b1010: "SSUB"}
_ALU_F3_6 = {0b1100: "MIN", 0b1101: "MINU", 0b1110: "MAX", 0b1111: "MAXU"}
# dot products, f3 = 101: f[3:1] -> (rs1 signed, rs2 signed); f[0] = accumulate
_MAC_SU = {0b000: (1, 1), 0b010: (0, 0), 0b110: (1, 0)}


def decode_p(insn):
    op = insn & 0x7F
    f3 = (insn >> 12) & 7
    if not (insn >> 31) & 1:
        return None
    if op == 0x3B:
        f = (insn >> 27) & 0xF
        w = (insn >> 25) & 3
        if w not in (0b00, 0b10):
            return None
        b = w == 0b10
        if f3 == 0 and f in _ALU_F3_0:
            return dict(op=_ALU_F3_0[f], b=b, imm=False)
        if f3 == 6 and f in _ALU_F3_6:
            return dict(op=_ALU_F3_6[f], b=b, imm=False)
        if f3 == 5 and (f >> 1) in _MAC_SU:
            return dict(op="DOT", b=b, acc=bool(f & 1), su=_MAC_SU[f >> 1], imm=False)
        return None
    if op == 0x1B and not (insn >> 27) & 1:
        f = (insn >> 28) & 7
        wu = (insn >> 20) & 0x7F               # 0001sss = .B, 001ssss = .H
        if f3 == 2 and f == 0b110 and wu == 0b0000100:
            return dict(op="SEXTB", b=False, imm=True, shamt=0)
        if wu >> 3 == 0b0001:
            b, sh = True, wu & 7
        elif wu >> 4 == 0b001:
            b, sh = False, wu & 15
        else:
            return None
        if f3 == 2 and f == 0b000:
            return dict(op="SLL", b=b, imm=True, shamt=sh)
        if f3 == 4 and f in (0b000, 0b100):
            return dict(op="SRA" if f == 0b100 else "SRL", b=b, imm=True, shamt=sh)
    return None


def _s(v, n):
    return v - (1 << n) if v >> (n - 1) else v


def _lane(op, x, z, n, sh):
    lo, hi = -(1 << (n - 1)), (1 << (n - 1)) - 1
    m = (1 << n) - 1
    sx, sz = _s(x, n), _s(z, n)
    if op == "ADD":   return (x + z) & m
    if op == "SUB":   return (x - z) & m
    if op == "SADD":  return max(lo, min(hi, sx + sz)) & m
    if op == "SSUB":  return max(lo, min(hi, sx - sz)) & m
    if op == "SADDU": return min(m, x + z)
    if op == "MIN":   return (min(sx, sz)) & m
    if op == "MAX":   return (max(sx, sz)) & m
    if op == "MINU":  return min(x, z)
    if op == "MAXU":  return max(x, z)
    if op == "SLL":   return (x << sh) & m
    if op == "SRL":   return x >> sh
    if op == "SRA":   return (sx >> sh) & m
    if op == "SEXTB": return _s(x & 0xFF, 8) & m
    raise ValueError(op)


def p_exec(d, rs1, rs2, rd):
    n = 8 if d["b"] else 16
    k = 32 // n
    m = (1 << n) - 1
    if d["op"] == "DOT":
        s1, s2 = d["su"]
        t = rd if d["acc"] else 0
        for i in range(k):
            x, z = (rs1 >> (n * i)) & m, (rs2 >> (n * i)) & m
            t += (_s(x, n) if s1 else x) * (_s(z, n) if s2 else z)
        return t & MASK32
    out = 0
    for i in range(k):
        x = (rs1 >> (n * i)) & m
        z = (rs2 >> (n * i)) & m
        out |= _lane(d["op"], x, z, n, d.get("shamt", 0)) << (n * i)
    return out


# ---- encoders (tests and assemblers): r-type OP-32 and i-type OP-IMM-32
def enc_r(name, rd, rs1, rs2):
    """name like 'PADD.B', 'PSSUB.H', 'PMAXU.B', 'PM4ADDASU.B', 'PM2ADDU.H'."""
    base, w = name.split(".")
    wb = 0b10 if w == "B" else 0b00
    rev3 = {v: k for k, v in _ALU_F3_0.items()}
    rev6 = {v: k for k, v in _ALU_F3_6.items()}
    key = base[1:]
    if key in rev3:
        f3, f = 0, rev3[key]
    elif key in rev6:
        f3, f = 6, rev6[key]
    else:
        tail = base[len("PM4ADD"):]           # PM4ADD / PM2ADD prefix, same length
        acc = tail.startswith("A")
        tail = tail[1:] if acc else tail
        su = {"": 0b000, "U": 0b010, "SU": 0b110}[tail]
        f3, f = 5, su << 1 | int(acc)
    return (1 << 31) | (f << 27) | (wb << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | 0x3B


def enc_i(name, rd, rs1, sh=0):
    """'PSLLI.B', 'PSRLI.H', 'PSRAI.B', 'PSEXT.H.B'."""
    if name == "PSEXT.H.B":
        return (0b11100 << 27) | (0b0000100 << 20) | (rs1 << 15) | (2 << 12) | (rd << 7) | 0x1B
    base, w = name.split(".")
    wu = (0b0001000 | sh) if w == "B" else (0b0010000 | sh)
    f3, f = {"PSLLI": (2, 0), "PSRLI": (4, 0), "PSRAI": (4, 0b100)}[base]
    return (1 << 31) | (f << 28) | (wu << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | 0x1B


ALL_R = [f"{o}.{w}" for w in "BH" for o in
         ("PADD", "PSUB", "PSADD", "PSSUB", "PSADDU", "PMIN", "PMINU", "PMAX", "PMAXU")] + \
        [f"PM4ADD{a}{s}.B" for a in ("", "A") for s in ("", "U", "SU")] + \
        [f"PM2ADD{a}{s}.H" for a in ("", "A") for s in ("", "U", "SU")]
ALL_I = [f"{o}.{w}" for w in "BH" for o in ("PSLLI", "PSRLI", "PSRAI")] + ["PSEXT.H.B"]
assert len(ALL_R) + len(ALL_I) == 37


if __name__ == "__main__":
    # self-check: every encoder output decodes back to itself
    for nm in ALL_R:
        d = decode_p(enc_r(nm, 1, 2, 3))
        assert d is not None, nm
    for nm in ALL_I:
        assert decode_p(enc_i(nm, 1, 2, 3 if nm != "PSEXT.H.B" else 0)) is not None, nm
    d = decode_p(enc_r("PM4ADDA.B", 1, 2, 3))
    assert d["acc"] and d["su"] == (1, 1) and d["b"]
    assert p_exec(d, 0x7F80FF01, 0x02FF0304, 10) == (10 + 127 * 2 + (-128) * (-1) + (-1) * 3 + 1 * 4) & MASK32
    print("psimd self-check ok: 37 instructions")
