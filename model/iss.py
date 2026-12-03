"""
OnionSoC instruction-set simulator (golden reference for the whole core).

Architectural, not cycle-accurate. It executes RV32IM + Zicsr + Zba/Zbb + a P subset (v2.2), M- and U-mode
(v2.2), PMP with 8 entries (v2.2), and traps, and
produces a retirement trace in exactly the format the RTL trace writer uses:

    <pc> <insn> <rd> <wdata>      (hex, rd=0 means no register write)

so that `scripts/trace_compare.py` can diff the two line by line.

Memory: Boot ROM 4 KB @0x0, SRAM 64 KB @0x1000_0000, sim-control @0x2000_F000
(EXIT/PUTC). Other peripheral accesses read as 0 / are ignored — programs used
for lock-step comparison must not depend on peripheral timing.
"""
import sys
import argparse
from rv32 import u32, s32, sext, alu, mdu, branch_taken, MASK32, bmu, decode_zb
from psimd import decode_p, p_exec

ROM_BASE, ROM_SIZE = 0x0000_0000, 4 * 1024
RAM_BASE, RAM_SIZE = 0x1000_0000, 64 * 1024
SIMCTRL = 0x2000_F000

# CSR addresses
CSR = dict(mstatus=0x300, misa=0x301, mie=0x304, mtvec=0x305, mscratch=0x340, mepc=0x341,
           mcause=0x342, mtval=0x343, mip=0x344, mcycle=0xB00, minstret=0xB02,
           mcycleh=0xB80, minstreth=0xB82, cycle=0xC00, time=0xC01, instret=0xC02,
           cycleh=0xC80, timeh=0xC81, instreth=0xC82, mvendorid=0xF11, marchid=0xF12,
           mimpid=0xF13, mhartid=0xF14, mcounteren=0x306,
           mtvt=0x307, mnxti=0x345, mintthresh=0x347, mscratchcsw=0x348, mscratchcswl=0x349,
           mintstatus=0xFB1)
MISA_VAL = (1 << 30) | (1 << 8) | (1 << 12) | (1 << 20)   # MXL=1 (32-bit), I, M, U (v2.2)
NPMP = 8


def pmp_check(cfg, addr_r, addr, priv_m, acc):
    """Privileged spec §3.7, 4-byte granularity (same rules as rtl/core/pmp.sv).
    acc: 1 = R, 2 = W, 4 = X. Accesses are aligned and <= 4 bytes, so they lie
    in one 4-byte granule. Returns True if the access is allowed."""
    w = addr >> 2
    for i in range(NPMP):
        a = (cfg[i] >> 3) & 3
        y = addr_r[i]
        if a == 0:
            continue
        if a == 1:
            lo = addr_r[i - 1] if i else 0
            hit = lo <= w < y
        elif a == 2:
            hit = w == y
        else:
            m = y ^ (y + 1)                      # ones on the trailing-ones bits and the 0 above
            hit = ((w ^ y) & ~m & 0xFFFF_FFFF) == 0
        if hit:
            if priv_m and not (cfg[i] & 0x80):
                return True
            return bool(cfg[i] & acc)
    return priv_m


class Trap(Exception):
    def __init__(self, cause, tval=0):
        self.cause, self.tval = cause, tval


class ISS:
    def __init__(self, zb=True):
        self.zb = zb                 # v2: Zba + Zbb implemented (False = v1 RV32IM behaviour)
        self.x = [0] * 32
        self.pc = ROM_BASE
        self.rom = bytearray(ROM_SIZE)
        self.ram = bytearray(RAM_SIZE)
        self.mstatus_mie = 0
        self.mstatus_mpie = 0
        self.csr = {k: 0 for k in ("mie", "mtvec", "mscratch", "mepc", "mcause", "mtval")}
        self.priv_m = 1           # v2.2: current privilege (1 = M, 0 = U)
        self.mpp_m = 0
        self.mprv = 0
        self.tw = 0
        self.mcounteren = 0
        self.pmpcfg = [0] * NPMP
        self.pmpaddr = [0] * NPMP
        self.mtvt = 0             # v2.2 CLIC (no interrupts in lock-step runs: mnxti reads 0)
        self.mth = 0
        self.mil = 0
        self.mpil = 0
        self.minhv = 0
        self.mip_ext = 0          # externally driven pending bits (unused in lockstep runs)
        self.cycle = 0
        self.instret = 0
        self.instret_written = False
        self.exit_code = None
        self.console = []
        self.trace = []

    # ------------------------------------------------------------------ memory
    def load_hex(self, path, base):
        """$readmemh-style word file (one 32-bit word per line) loaded at base."""
        mem, off = (self.rom, ROM_BASE) if base < RAM_BASE else (self.ram, RAM_BASE)
        addr = base - off
        for line in open(path):
            line = line.split("//")[0].strip()
            if not line:
                continue
            if line.startswith("@"):
                addr = int(line[1:], 16) * 4
                continue
            w = int(line, 16)
            mem[addr:addr + 4] = w.to_bytes(4, "little")
            addr += 4

    def _region(self, addr):
        if ROM_BASE <= addr < ROM_BASE + ROM_SIZE:
            return self.rom, addr - ROM_BASE
        if RAM_BASE <= addr < RAM_BASE + RAM_SIZE:
            return self.ram, addr - RAM_BASE
        return None, 0

    def dpriv_m(self):
        """effective privilege of loads/stores: MPRV in M-mode uses MPP"""
        return self.priv_m and (not self.mprv or self.mpp_m)

    def read(self, addr, size, cause):
        if addr % size:
            raise Trap(4 if cause == 5 else cause, addr)   # misaligned load
        if not pmp_check(self.pmpcfg, self.pmpaddr, addr, self.dpriv_m(), 1):
            raise Trap(5, addr)                            # load access fault
        mem, off = self._region(addr)
        if mem is None:
            return 0                     # peripherals read 0 in the ISS
        return int.from_bytes(mem[off:off + size], "little")

    def write(self, addr, size, val):
        if addr % size:
            raise Trap(6, addr)
        if not pmp_check(self.pmpcfg, self.pmpaddr, addr, self.dpriv_m(), 2):
            raise Trap(7, addr)                            # store access fault
        if addr == SIMCTRL:
            if val & 1:
                self.exit_code = val >> 1
            return
        if addr == SIMCTRL + 4:
            self.console.append(chr(val & 0xFF))
            return
        mem, off = self._region(addr)
        if mem is None or mem is self.rom:
            return
        mem[off:off + size] = (val & ((1 << (8 * size)) - 1)).to_bytes(size, "little")

    def fetch(self, addr):
        if addr & 3:
            raise Trap(0, addr)
        mem, off = self._region(addr)
        if mem is None or not pmp_check(self.pmpcfg, self.pmpaddr, addr, self.priv_m, 4):
            raise Trap(1, addr)
        return int.from_bytes(mem[off:off + 4], "little")

    # ------------------------------------------------------------------ CSRs
    def csr_priv(self, a):
        """U-mode may only touch user CSRs, and counters only where mcounteren allows"""
        if self.priv_m:
            return
        if (a >> 8) & 3:
            raise Trap(2)
        if (a & 0xF00) == 0xC00 and (a & 0x7F) < 3 and not (self.mcounteren >> (a & 3)) & 1:
            raise Trap(2)

    def csr_read(self, a):
        if a == CSR["mstatus"]:
            return ((self.mstatus_mie << 3) | (self.mstatus_mpie << 7) | (3 * self.mpp_m << 11) |
                    (self.mprv << 17) | (self.tw << 21))
        if a == CSR["mcounteren"]:
            return self.mcounteren
        if a in (0x3A0, 0x3A1):
            k = 4 * (a & 1)
            return sum(self.pmpcfg[k + b] << (8 * b) for b in range(4))
        if 0x3B0 <= a < 0x3B8:
            return self.pmpaddr[a - 0x3B0]
        if 0x3A2 <= a <= 0x3AF or 0x3B8 <= a <= 0x3EF:
            return 0                              # unimplemented PMP CSRs read 0
        if a == CSR["misa"]:
            return MISA_VAL
        if a == CSR["mip"]:
            return self.mip_ext
        if a == CSR["mcause"] and self.clic():
            c = self.csr["mcause"]
            return ((c & 0x8000_0FFF) | (self.minhv << 30) | (3 * self.mpp_m << 28) |
                    (self.mstatus_mpie << 27) | (self.mpil << 16))
        if a == CSR["mtvt"]:
            return self.mtvt
        if a == CSR["mintstatus"]:
            return self.mil << 24
        if a == CSR["mintthresh"]:
            return self.mth
        if a == CSR["mnxti"]:
            return 0
        if a == CSR["mscratchcsw"]:
            return self.csw_src if self.mpp_m else self.csr["mscratch"]
        if a == CSR["mscratchcswl"]:
            return self.csr["mscratch"] if self.swap_l() else self.csw_src
        for k in ("mie", "mtvec", "mscratch", "mepc", "mcause", "mtval"):
            if a == CSR[k]:
                return self.csr[k]
        if a in (CSR["mcycle"], CSR["cycle"]):
            return self.cycle & MASK32
        if a in (CSR["mcycleh"], CSR["cycleh"]):
            return self.cycle >> 32
        if a in (CSR["minstret"], CSR["instret"]):
            return self.instret & MASK32
        if a in (CSR["minstreth"], CSR["instreth"]):
            return self.instret >> 32
        if a in (CSR["time"], CSR["timeh"]):
            return 0
        if a in (CSR["mvendorid"], CSR["marchid"], CSR["mhartid"]):
            return 0
        if a == CSR["mimpid"]:
            return 1
        raise Trap(2)

    def csr_write(self, a, v):
        if (a >> 10) == 3:               # read-only CSR space
            raise Trap(2)
        if a == CSR["mstatus"]:
            self.mstatus_mie = (v >> 3) & 1
            self.mstatus_mpie = (v >> 7) & 1
            self.mpp_m = int(((v >> 11) & 3) == 3)       # WARL: S / reserved -> U
            self.mprv = (v >> 17) & 1
            self.tw = (v >> 21) & 1
        elif a == CSR["mcounteren"]:
            self.mcounteren = v & 7
        elif a in (0x3A0, 0x3A1):
            k = 4 * (a & 1)
            for b in range(4):
                if not self.pmpcfg[k + b] & 0x80:      # locked entries ignore writes
                    c = (v >> (8 * b)) & 0x9F
                    if not c & 1:
                        c &= ~2                        # R = 0, W = 1 is reserved -> W = 0
                    self.pmpcfg[k + b] = c
        elif 0x3B0 <= a < 0x3B8:
            i = a - 0x3B0
            locked = self.pmpcfg[i] & 0x80 or (i + 1 < NPMP and self.pmpcfg[i + 1] & 0x80 and
                                               (self.pmpcfg[i + 1] >> 3) & 3 == 1)
            if not locked:
                self.pmpaddr[i] = v
        elif 0x3A2 <= a <= 0x3AF or 0x3B8 <= a <= 0x3EF:
            pass                                       # read-only zero
        elif a == CSR["mie"]:
            self.csr["mie"] = v & 0x888
        elif a == CSR["mtvec"]:                           # 00 direct, 01 vectored, 11 CLIC
            self.csr["mtvec"] = (v & ~0x3C) if (v & 3) == 3 else (v & ~2 & MASK32)
        elif a == CSR["mtvt"]:
            self.mtvt = v & ~0x3F
        elif a == CSR["mintthresh"]:
            self.mth = v & 0xFF
        elif a == CSR["mnxti"]:
            pass                                          # mstatus side effect: see execute()
        elif a == CSR["mscratchcsw"]:
            if not self.mpp_m:
                self.csr["mscratch"] = v
        elif a == CSR["mscratchcswl"]:
            if self.swap_l():
                self.csr["mscratch"] = v
        elif a == CSR["mepc"]:
            self.csr["mepc"] = v & ~3 & MASK32
        elif a == CSR["mcause"]:
            self.csr["mcause"] = v
            if self.clic():                               # mpp / mpie alias mstatus
                self.minhv = (v >> 30) & 1
                self.mpil = (v >> 16) & 0xFF
                self.mpp_m = int(((v >> 28) & 3) == 3)
                self.mstatus_mpie = (v >> 27) & 1
        elif a in (CSR["mscratch"], CSR["mtval"]):
            self.csr[{CSR["mscratch"]: "mscratch", CSR["mtval"]: "mtval"}[a]] = v
        elif a == CSR["mcycle"]:
            self.cycle = (self.cycle & ~MASK32) | v
        elif a == CSR["mcycleh"]:
            self.cycle = (self.cycle & MASK32) | (v << 32)
        elif a == CSR["minstret"]:
            self.instret = (self.instret & ~MASK32) | v
            self.instret_written = True
        elif a == CSR["minstreth"]:
            self.instret = (self.instret & MASK32) | (v << 32)
            self.instret_written = True
        elif a in (CSR["misa"], CSR["mip"]):
            pass                          # WARL, ignored
        else:
            raise Trap(2)

    def clic(self):
        return (self.csr["mtvec"] & 3) == 3

    def swap_l(self):
        return (self.mpil == 0) != (self.mil == 0)

    def take_trap(self, cause, tval, interrupt=False):
        self.csr["mepc"] = self.pc
        self.csr["mcause"] = ((1 << 31) | cause) if interrupt else cause
        self.csr["mtval"] = tval
        self.mstatus_mpie, self.mstatus_mie = self.mstatus_mie, 0
        self.mpp_m, self.priv_m = self.priv_m, 1
        self.mpil = self.mil
        self.minhv = 0
        base = self.csr["mtvec"] & ~3
        if self.clic():
            self.pc = self.csr["mtvec"] & ~0x3F       # exceptions (no interrupts in the ISS)
        elif interrupt and (self.csr["mtvec"] & 1):
            self.pc = u32(base + 4 * cause)
        else:
            self.pc = base

    # ------------------------------------------------------------------ execute
    def step(self):
        pc = self.pc
        insn = 0
        try:
            insn = self.fetch(pc)
            rd, wdata, next_pc = self.execute(insn, pc)
        except Trap as t:
            self.take_trap(t.cause, insn if t.cause == 2 else t.tval)
            self.cycle += 1
            return
        if rd:
            self.x[rd] = u32(wdata)
        self.trace.append(f"{pc:08x} {insn:08x} {rd:02d} {u32(wdata) if rd else 0:08x}")
        self.pc = next_pc
        if not self.instret_written:      # a CSR write replaces the increment
            self.instret += 1
        self.instret_written = False
        self.cycle += 1

    def execute(self, insn, pc):
        op = insn & 0x7F
        rd = (insn >> 7) & 31
        f3 = (insn >> 12) & 7
        rs1 = (insn >> 15) & 31
        rs2 = (insn >> 20) & 31
        f7 = insn >> 25
        a, b = self.x[rs1], self.x[rs2]
        imm_i = sext(insn >> 20, 12)
        imm_s = sext(((insn >> 25) << 5) | ((insn >> 7) & 31), 12)
        imm_b = sext((((insn >> 31) & 1) << 12) | (((insn >> 7) & 1) << 11) |
                     (((insn >> 25) & 0x3F) << 5) | (((insn >> 8) & 0xF) << 1), 13)
        imm_u = insn & 0xFFFFF000
        imm_j = sext((((insn >> 31) & 1) << 20) | (((insn >> 12) & 0xFF) << 12) |
                     (((insn >> 20) & 1) << 11) | (((insn >> 21) & 0x3FF) << 1), 21)
        npc = u32(pc + 4)
        if op == 0x37:                                   # LUI
            return rd, imm_u, npc
        if op == 0x17:                                   # AUIPC
            return rd, u32(pc + imm_u), npc
        if op == 0x6F:                                   # JAL
            t = u32(pc + imm_j)
            if t & 3:
                raise Trap(0, t)
            return rd, npc, t
        if op == 0x67 and f3 == 0:                       # JALR
            t = u32(a + imm_i) & ~1
            if t & 3:
                raise Trap(0, t)
            return rd, npc, t
        if op == 0x63 and f3 not in (2, 3):              # branches
            if branch_taken(f3, a, b):
                t = u32(pc + imm_b)
                if t & 3:
                    raise Trap(0, t)
                return 0, 0, t
            return 0, 0, npc
        if op == 0x03 and f3 in (0, 1, 2, 4, 5):         # loads
            addr = u32(a + imm_i)
            size = {0: 1, 1: 2, 2: 4, 4: 1, 5: 2}[f3]
            v = self.read(addr, size, 4)
            if f3 == 0:
                v = sext(v, 8)
            elif f3 == 1:
                v = sext(v, 16)
            return rd, v, npc
        if op == 0x23 and f3 in (0, 1, 2):               # stores
            addr = u32(a + imm_s)
            self.write(addr, 1 << f3, b)
            return 0, 0, npc
        pd = decode_p(insn)                             # v2.2: packed SIMD (P draft 020 subset)
        if pd is not None:
            return rd, p_exec(pd, a, rs2 if pd["imm"] else b, self.x[rd]), npc
        zb = decode_zb(insn) if self.zb else None       # v2: Zba/Zbb
        if zb is not None:
            return rd, bmu(zb, a, rs2 if op == 0x13 else b), npc
        if op == 0x13:                                   # OP-IMM
            if f3 == 1:
                if f7 != 0:
                    raise Trap(2, insn)
                return rd, alu("SLL", a, rs2), npc
            if f3 == 5:
                if f7 == 0:
                    return rd, alu("SRL", a, rs2), npc
                if f7 == 0x20:
                    return rd, alu("SRA", a, rs2), npc
                raise Trap(2, insn)
            name = {0: "ADD", 2: "SLT", 3: "SLTU", 4: "XOR", 6: "OR", 7: "AND"}[f3]
            return rd, alu(name, a, imm_i), npc
        if op == 0x33:                                   # OP
            if f7 == 1:
                return rd, mdu(["MUL", "MULH", "MULHSU", "MULHU", "DIV", "DIVU",
                                "REM", "REMU"][f3], a, b), npc
            table = {(0, 0): "ADD", (0, 0x20): "SUB", (1, 0): "SLL", (2, 0): "SLT",
                     (3, 0): "SLTU", (4, 0): "XOR", (5, 0): "SRL", (5, 0x20): "SRA",
                     (6, 0): "OR", (7, 0): "AND"}
            if (f3, f7) not in table:
                raise Trap(2, insn)
            return rd, alu(table[(f3, f7)], a, b), npc
        if op == 0x0F and f3 in (0, 1):                  # FENCE / FENCE.I (others reserved)
            return 0, 0, npc
        if op == 0x73:                                   # SYSTEM
            if f3 == 0:
                if insn == 0x00000073:
                    raise Trap(11 if self.priv_m else 8)  # ECALL from M / U
                if insn == 0x00100073:
                    raise Trap(3, pc)                    # EBREAK
                if insn == 0x30200073:                   # MRET
                    if not self.priv_m:
                        raise Trap(2, insn)
                    self.mstatus_mie, self.mstatus_mpie = self.mstatus_mpie, 1
                    self.priv_m, self.mpp_m = self.mpp_m, 0
                    if not self.priv_m:
                        self.mprv = 0
                    self.mil = self.mpil
                    if self.clic() and self.minhv:           # refetch the vector at mepc
                        self.minhv = 0
                        return 0, 0, self.fetch(self.csr["mepc"]) & ~1
                    return 0, 0, self.csr["mepc"]
                if insn == 0x10500073:                   # WFI = nop (illegal in U if TW)
                    if not self.priv_m and self.tw:
                        raise Trap(2, insn)
                    return 0, 0, npc
                raise Trap(2, insn)
            if f3 == 4:
                raise Trap(2, insn)
            csr_a = insn >> 20
            self.csr_priv(csr_a)
            src = rs1 if f3 & 4 else a                   # immediate forms use zimm
            kind = f3 & 3
            if (csr_a in (CSR["mscratchcsw"], CSR["mscratchcswl"]) and kind != 1) or \
               (csr_a == CSR["mnxti"] and kind == 1):
                raise Trap(2, insn)
            self.csw_src = src
            old = self.csr_read(csr_a)
            do_write = kind == 1 or rs1 != 0
            if csr_a == CSR["mnxti"] and do_write:          # updates mstatus.MIE like mstatus
                if (csr_a >> 10) == 3:
                    raise Trap(2, insn)
                bit = (src >> 3) & 1
                self.mstatus_mie = (self.mstatus_mie | bit) if kind == 2 else (self.mstatus_mie & ~bit & 1)
                return rd, old, npc
            if do_write:
                new = {1: src, 2: old | src, 3: old & ~src & MASK32}[kind]
                self.csr_write(csr_a, new)
            return rd, old, npc
        raise Trap(2, insn)

    def run(self, max_steps=10_000_000):
        for _ in range(max_steps):
            if self.exit_code is not None:
                break
            self.step()
        return self.exit_code


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rom")
    ap.add_argument("--ram")
    ap.add_argument("--trace")
    ap.add_argument("--max", type=int, default=5_000_000)
    args = ap.parse_args()
    iss = ISS()
    if args.rom:
        iss.load_hex(args.rom, ROM_BASE)
    if args.ram:
        iss.load_hex(args.ram, RAM_BASE)
    code = iss.run(args.max)
    sys.stdout.write("".join(iss.console))
    if args.trace:
        with open(args.trace, "w") as f:
            f.write("\n".join(iss.trace) + "\n")
    print(f"\n[iss] exit={code} instret={iss.instret}")
    sys.exit(0 if code == 0 else 1)


if __name__ == "__main__":
    main()
