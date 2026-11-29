"""
OnionSoC golden model: RV32IM arithmetic and instruction semantics.

These pure functions are the *specification* the RTL is checked against. They are
written for clarity, not speed: every operation is done on Python integers and
masked back to 32 bits, so there is no hidden reliance on machine word size.

Conventions
-----------
* All register values are unsigned Python ints in [0, 2**32).
* `s32(x)` reinterprets as two's complement.
"""

MASK32 = 0xFFFF_FFFF


def s32(x: int) -> int:
    """Interpret a 32-bit pattern as a signed integer."""
    x &= MASK32
    return x - (1 << 32) if x & 0x8000_0000 else x


def u32(x: int) -> int:
    return x & MASK32


def sext(value: int, bits: int) -> int:
    """Sign-extend a `bits`-wide field to 32 bits (returns unsigned pattern)."""
    value &= (1 << bits) - 1
    if value & (1 << (bits - 1)):
        value -= 1 << bits
    return u32(value)


# --------------------------------------------------------------------------
# ALU (base integer). Op names match rtl/core/onion_pkg.sv alu_op_e.
# --------------------------------------------------------------------------
ALU_OPS = ["ADD", "SUB", "SLL", "SLT", "SLTU", "XOR", "SRL", "SRA", "OR", "AND", "PASSB"]


def alu(op: str, a: int, b: int) -> int:
    a, b = u32(a), u32(b)
    sh = b & 31
    if op == "ADD":
        return u32(a + b)
    if op == "SUB":
        return u32(a - b)
    if op == "SLL":
        return u32(a << sh)
    if op == "SLT":
        return int(s32(a) < s32(b))
    if op == "SLTU":
        return int(a < b)
    if op == "XOR":
        return a ^ b
    if op == "SRL":
        return a >> sh
    if op == "SRA":
        return u32(s32(a) >> sh)
    if op == "OR":
        return a | b
    if op == "AND":
        return a & b
    if op == "PASSB":
        return b
    raise ValueError(op)


def branch_taken(funct3: int, a: int, b: int) -> bool:
    return {
        0b000: a == b,
        0b001: a != b,
        0b100: s32(a) < s32(b),
        0b101: s32(a) >= s32(b),
        0b110: u32(a) < u32(b),
        0b111: u32(a) >= u32(b),
    }[funct3]


# --------------------------------------------------------------------------
# M extension. RISC-V defines results for division by zero and overflow
# (no traps), which we spell out explicitly here.
# --------------------------------------------------------------------------
MDU_OPS = ["MUL", "MULH", "MULHSU", "MULHU", "DIV", "DIVU", "REM", "REMU"]


def mdu(op: str, a: int, b: int) -> int:
    a, b = u32(a), u32(b)
    sa, sb = s32(a), s32(b)
    if op == "MUL":
        return u32(a * b)
    if op == "MULH":
        return u32((sa * sb) >> 32)
    if op == "MULHSU":
        return u32((sa * b) >> 32)
    if op == "MULHU":
        return u32((a * b) >> 32)
    if op == "DIV":
        if b == 0:
            return MASK32                      # -1
        if sa == -(1 << 31) and sb == -1:
            return a                           # overflow: result = dividend
        q = abs(sa) // abs(sb)                 # truncate toward zero
        return u32(q if (sa < 0) == (sb < 0) else -q)
    if op == "DIVU":
        return MASK32 if b == 0 else a // b
    if op == "REM":
        if b == 0:
            return a
        if sa == -(1 << 31) and sb == -1:
            return 0
        r = abs(sa) % abs(sb)
        return u32(-r if sa < 0 else r)        # sign follows dividend
    if op == "REMU":
        return a if b == 0 else a % b
    raise ValueError(op)


# --------------------------------------------------------------------------
# Restoring division, written the way the RTL does it (1 quotient bit per
# step). Used to prove the iterative algorithm matches the closed form above.
# --------------------------------------------------------------------------
def restoring_divu(n: int, d: int, steps: int = 32):
    """Unsigned n/d by shift-subtract. Returns (q, r). d==0 gives q=all-ones, r=n."""
    rem = 0
    q = 0
    for i in range(steps - 1, -1, -1):
        rem = (rem << 1) | ((n >> i) & 1)     # bring down next dividend bit
        trial = rem - d
        if trial >= 0:                         # fits: quotient bit = 1
            rem = trial
            q |= 1 << i
    return q & MASK32, rem & MASK32


def iterative_div(op: str, a: int, b: int) -> int:
    """DIV/DIVU/REM/REMU via restoring division on magnitudes + sign fix-up."""
    signed = op in ("DIV", "REM")
    sa, sb = (s32(a), s32(b)) if signed else (u32(a), u32(b))
    na, nb = abs(sa), abs(sb)
    q, r = restoring_divu(na, nb)
    if signed:
        if b == 0:
            q = MASK32                          # all ones naturally; sign fix must not apply
        elif (sa < 0) != (sb < 0):
            q = u32(-q)
        if sa < 0:
            r = u32(-r)
    return q if op in ("DIV", "DIVU") else r
