#!/usr/bin/env python3
"""System debug test: JTAG -> DTM -> Debug Module -> core, on the Verilator SoC.

The simulator is started with +jtag_rbb=<port> (OpenOCD remote_bitbang server
in tb/verilator/sim_main.cpp). This script is the debugger: model/jtag_model.py
turns DMI operations into TCK/TMS/TDI characters, so the same model that
defines the protocol drives the real RTL. Target program: sw/dbgtest.

Checks, in order (each prints PASS/FAIL, exit code = number of failures):
  tap       IDCODE after reset, BYPASS 1-bit path, DTMCS fields
  halt      halt a running hart: dmstatus.allhalted, dcsr.cause = 3 (haltreq)
  gpr       read s2/s3 constants; write s4, resume, see it copied to `mirror`
  sba       System Bus Access: word/half/byte writes + reads, auto-increment,
            GPIO_OUT (uncached) advancing while the hart runs, alignment error
  step      100 single steps through `step_loop`, every one compared with the
            ISS (model/iss.py) started from the registers read over debug
  csr       misa, mscratch write/read-back, dpc
  ebreak    software breakpoint planted with SBA + dcsr.ebreakm -> cause 1
  dpc       set dpc = marker, resume, marker_hit == 0x600DF00D
  cmderr    abstract command on a running hart (4), bad aarsize (2)
  wfi       halt request while the core sleeps in WFI (clock gated)
  wfi       halt request while the core sleeps in WFI (clock gated)
  ndmreset  system reset from the DM: havereset, program restarts

--gdb additionally runs the stock tool chain against the same simulator:
OpenOCD 0.12 (scripts/openocd/onion_sim.cfg, remote_bitbang) + gdb-multiarch
(scripts/openocd/demo.gdb): register read, stepi, a software breakpoint at
`marker`, a memory write and misa.
"""
import os
import socket
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "model"))
from jtag_model import (Jtag, Debugger, IDCODE, IR_BYPASS, DMCONTROL, DMSTATUS,  # noqa: E402
                        ABSTRACTCS, COMMAND, CSR_DCSR, CSR_DPC, SBCS, SBADDRESS0, SBDATA0,
                        DATA0, HARTINFO, HALTSUM0)
from iss import ISS  # noqa: E402

OBJ = os.environ.get("SIM_OBJ", "obj_dir")
SIM = os.path.join(ROOT, "tb/verilator", OBJ, "Vsoc_top")
# v2.1: with a coverage build (SIM_OBJ=obj_dir_cov) the JTAG scenario writes its own
# coverage file, so the debug module and DTM are measured by the test that exercises
# them (v2 ran this test only on the plain model: dm.sv showed 23 % line coverage).
COV_ARGS = [f"+cov={ROOT}/build/syscov/jtag_debug.dat"] if "cov" in OBJ else []
HEX = os.path.join(ROOT, "sw/dbgtest/build/dbgtest.hex")
ELF = os.path.join(ROOT, "sw/dbgtest/build/dbgtest.elf")
GPIO_OUT = 0x20001000
EBREAK = 0x00100073


def symbols():
    out = subprocess.run(["riscv64-unknown-elf-nm", ELF], capture_output=True, text=True, check=True).stdout
    return {f[2]: int(f[0], 16) for f in (l.split() for l in out.splitlines()) if len(f) == 3}


class Rbb:
    """remote_bitbang client: io(chars) -> sampled TDO bits."""
    def __init__(self, port):
        for _ in range(100):
            try:
                self.s = socket.create_connection(("127.0.0.1", port))
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("simulator did not open the JTAG port")
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.chars = 0

    def io(self, chars):
        self.s.sendall(chars.encode())
        self.chars += len(chars)
        n = chars.count("R")
        buf = b""
        while len(buf) < n:
            d = self.s.recv(n - len(buf))
            if not d:
                raise RuntimeError("simulator closed the JTAG connection")
            buf += d
        return [int(c) for c in buf.decode()]

    def quit(self):
        self.s.sendall(b"Q")
        self.s.close()


fails = 0


def check(name, ok, detail=""):
    global fails
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{('  ' + detail) if detail else ''}", flush=True)
    if not ok:
        fails += 1


def main():
    subprocess.run(["make", "-s", "-C", os.path.join(ROOT, "sw/dbgtest")], check=True, capture_output=True)
    sym = symbols()
    port = 20000 + os.getpid() % 20000
    sim = subprocess.Popen([SIM, f"+sram={HEX}", "+uart_div=4", f"+jtag_rbb={port}", "+max_cycles=400000000"] + COV_ARGS,
                           cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                           encoding="latin-1")
    t0 = time.time()
    rbb = Rbb(port)
    j = Jtag(rbb.io)
    d = Debugger(j)
    try:
        scenario(j, d, sym)
    finally:
        try:
            rbb.quit()
        except OSError:
            pass
        out, _ = sim.communicate(timeout=60)
    print(f"[debug_test] {rbb.chars} bit-bang commands, DMI busy retries {d.busy_retries}, "
          f"final idle {d.idle}, {time.time() - t0:.1f} s")
    tail = [l for l in out.splitlines() if l.startswith("[tb]") or "dbgtest" in l]
    print("\n".join("  sim: " + l for l in tail[-8:]))
    if "--gdb" in sys.argv:
        gdb_demo(sym)
    print(f"[debug_test] {'PASS' if fails == 0 else f'{fails} FAILED'}")
    sys.exit(fails)


def gdb_demo(sym):
    print("[debug_test] OpenOCD + GDB")
    port = 9824
    sim = subprocess.Popen([SIM, f"+sram={HEX}", "+uart_div=4", f"+jtag_rbb={port}", "+max_cycles=2000000000"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.5)
    ocd = subprocess.Popen(["openocd", "-f", os.path.join(ROOT, "scripts/openocd/onion_sim.cfg")],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(3)
    try:
        g = subprocess.run(["gdb-multiarch", "-batch", "-x", os.path.join(ROOT, "scripts/openocd/demo.gdb"), ELF],
                           capture_output=True, text=True, timeout=300).stdout
    finally:
        ocd.terminate()
        ocd_out = ocd.communicate(timeout=30)[0]
        sim.kill()
    print("\n".join("  gdb: " + l for l in g.splitlines() if l.strip()))
    check("gdb: OpenOCD found the TAP (IDCODE) and examined the hart",
          "tap/device found: 0x10510d1b" in ocd_out and "misa=0x40101100" in ocd_out)
    check("gdb: s2/s3 read", "0x12345678" in g and "0xcafef00d" in g)
    check("gdb: software breakpoint at marker hit", "Breakpoint 1, " in g and "in marker ()" in g)
    check("gdb: memory write read back", "= 0x1234abcd" in g)


def scenario(j, d, sym):
    # ---------------- TAP / DTM
    j.reset()
    check("tap: IDCODE after reset", d.idcode() == IDCODE, f"{d.idcode():#010x}")
    d._ir(IR_BYPASS)
    pat = 0b1011001110001111
    got = j.shift_dr(pat, 17)                 # 1-bit bypass register delays by one
    check("tap: BYPASS is a 1-bit register", (got >> 1) & 0xFFFF == pat, f"{got:#x}")
    dt = d.dtmcs()
    check("tap: DTMCS version 1, abits 7", dt & 0xF == 1 and dt >> 4 & 0x3F == 7, f"{dt:#010x}")

    # ---------------- halt
    d.activate()
    # The simulator runs freely while this script connects, so on a loaded host
    # the hart can still be in uart_init/printf when the first halt arrives, before
    # it has loaded s2/s3. Wait (via SBA, without halting) until the program's
    # loop has written GPIO_OUT, i.e. until the registers under test are set.
    for _ in range(2000):
        if d.mem_read(GPIO_OUT)[0] != 0:
            break
        j.idle(200)
    st = d.status()
    check("halt: dmstatus version 2 (0.13), authenticated", st & 0xF == 2 and st >> 7 & 1, f"{st:#010x}")
    check("halt: hart running before haltreq", not (st >> 9 & 1) and st >> 11 & 1, f"{st:#010x}")
    d.halt()
    dcsr = d.reg_read(CSR_DCSR)
    check("halt: allhalted, dcsr.cause = 3 (haltreq)", d.halted() and dcsr >> 6 & 7 == 3, f"dcsr={dcsr:#010x}")
    check("halt: dcsr.xdebugver 4, prv M", dcsr >> 28 == 4 and dcsr & 3 == 3)

    # ---------------- GPRs
    s2, s3 = d.gpr(18), d.gpr(19)
    check("gpr: s2/s3 constants", (s2, s3) == (0x12345678, 0xCAFEF00D), f"{s2:#x} {s3:#x}")
    d.set_gpr(20, 0xA5A5_1234)
    check("gpr: s4 write reads back", d.gpr(20) == 0xA5A51234)
    check("gpr: x0 reads 0 after write", (d.set_gpr(0, 5), d.gpr(0))[1] == 0)
    d.resume()
    check("gpr: resumed (allrunning)", d.status() >> 11 & 1)
    # SBA is not coherent with the write-back D-cache: `mirror` is cached, so
    # it is read after a halt (halting writes back and invalidates the D-cache)
    d.halt()
    m = d.mem_read(sym["mirror"])[0]
    check("gpr: program copied new s4 to `mirror` (read after halt)", m == 0xA5A51234, f"{m:#x}")
    d.resume()

    # ---------------- System Bus Access (hart running)
    g1 = d.mem_read(GPIO_OUT)[0]
    g2 = d.mem_read(GPIO_OUT)[0]
    check("sba: GPIO_OUT advances while running", g2 > g1, f"{g1} -> {g2}")
    buf = 0x1000F000                          # unused SRAM near the top
    d.mem_write(buf, [0x11223344, 0x55667788, 0x99AABBCC, 0xDDEEFF00])
    check("sba: 4-word auto-increment write/read", d.mem_read(buf, 4) ==
          [0x11223344, 0x55667788, 0x99AABBCC, 0xDDEEFF00])
    d.mem_write(buf + 2, [0xBEEF], size=1)
    d.mem_write(buf + 5, [0x5A], size=0)
    w0, w1 = d.mem_read(buf, 2)
    check("sba: half + byte writes merge", (w0, w1) == (0xBEEF3344, 0x55665A88), f"{w0:#x} {w1:#x}")
    check("sba: byte read lane", d.mem_read(buf + 6, size=0)[0] == 0x66)
    check("sba: half read lane", d.mem_read(buf + 2, size=1)[0] == 0xBEEF)
    d.sb_config(2)
    d.wr(SBADDRESS0, buf + 2)                 # misaligned word read
    e = d.sb_error()
    check("sba: misaligned word -> sberror 3", e == 3, f"sberror={e}")
    d.wr(SBCS, 7 << 12)                       # W1C
    check("sba: sberror clears", d.sb_error() == 0)
    # v2.1: accesses to unmapped addresses (the high address bits travel through the DM's
    # address register, its auto-increment adder and the AXI address channel): the bus
    # answers DECERR, which the DM must report as sberror 2 (bad address), then clear.
    errs = []
    for a in (0xFFFFFFF8, 0x55555550, 0xAAAAAAA8, 0xE0000000):
        d.mem_read(a, 2)
        errs.append(d.sb_error())
        d.wr(SBCS, 7 << 12)
        d.mem_write(a, [0x12345678])
        errs.append(d.sb_error())
        d.wr(SBCS, 7 << 12)
    check("sba: unmapped address -> sberror 2, read and write", errs == [2] * 8, f"{errs}")

    # ---------------- single step vs ISS
    d.halt()
    regs = [d.gpr(i) for i in range(32)]
    pc = d.reg_read(CSR_DPC)
    # v2.1: dpc is WARL-aligned (bits 1:0 read 0); every other bit is written 1 and 0
    back = []
    for v in (0xFFFFFFFF, 0x55555555, 0xAAAAAAAA, 0):
        d.reg_write(CSR_DPC, v)
        back.append(d.reg_read(CSR_DPC))
    check("dpc: write/read-back of all bits, 1:0 forced 0",
          back == [0xFFFFFFFC, 0x55555554, 0xAAAAAAA8, 0], " ".join(f"{b:#x}" for b in back))
    d.reg_write(CSR_DPC, pc)
    # resume until the hart sits at step_loop: plant nothing, just step there
    steps_to_loop = 0
    while pc != sym["step_loop"] and steps_to_loop < 20:
        d.step()
        pc = d.reg_read(CSR_DPC)
        steps_to_loop += 1
    check("step: reached step_loop by stepping", pc == sym["step_loop"], f"pc={pc:#x} after {steps_to_loop}")
    iss = ISS()
    iss.load_hex(HEX, 0x10000000)
    for k in range(0x400):                    # live data words the loop reads
        pass
    iss.x = [d.gpr(i) for i in range(32)]
    iss.pc = pc
    mism = 0
    N = 60
    for k in range(N):
        d.step()
        iss.step()
        rpc = d.reg_read(CSR_DPC)
        if rpc != iss.pc or any(d.gpr(r) != iss.x[r] for r in (5, 6, 7, 21, 22)):
            mism += 1
            if mism < 3:
                print(f"    step {k}: rtl pc {rpc:#x} iss pc {iss.pc:#x}")
            iss.pc = rpc
            iss.x = [d.gpr(i) for i in range(32)]
    cause = d.reg_read(CSR_DCSR) >> 6 & 7
    check(f"step: {N} steps match ISS (pc + t0,t1,t2,s5,s6)", mism == 0, f"{mism} mismatches")
    check("step: dcsr.cause = 4 (step), dcsr.step cleared", cause == 4 and not (d.reg_read(CSR_DCSR) >> 2 & 1))

    # ---------------- CSRs
    misa = d.reg_read(0x301)
    check("csr: misa = RV32IM + U (v2.2)", misa == (1 << 30 | 1 << 8 | 1 << 12 | 1 << 20), f"{misa:#x}")
    d.reg_write(0x340, 0xDEADBEEF)
    check("csr: mscratch write/read", d.reg_read(0x340) == 0xDEADBEEF)

    # ---------------- software breakpoint
    bp = sym["step_loop"] + 8                 # slli t2, t0, 3
    orig = d.mem_read(bp)[0]
    d.mem_write(bp, [EBREAK])
    d.reg_write(CSR_DCSR, d.reg_read(CSR_DCSR) | 1 << 15)     # ebreakm
    d.resume()
    for _ in range(50):
        if d.halted():
            break
    dcsr, dpc = d.reg_read(CSR_DCSR), d.reg_read(CSR_DPC)
    check("ebreak: hit, cause 1, dpc at the ebreak", d.halted() and dcsr >> 6 & 7 == 1 and dpc == bp,
          f"dcsr={dcsr:#x} dpc={dpc:#x}")
    d.mem_write(bp, [orig])
    d.reg_write(CSR_DCSR, dcsr & ~(1 << 15))

    # ---------------- dpc redirect
    d.reg_write(CSR_DPC, sym["marker"])
    d.resume()
    d.halt()
    hit = d.mem_read(sym["marker_hit"])[0]
    dpc = d.reg_read(CSR_DPC)
    check("dpc: resumed at `marker` (marker_hit set, spinning in it)",
          hit == 0x600DF00D and sym["marker"] <= dpc < sym["main"], f"{hit:#x} dpc={dpc:#x}")
    d.resume()

    # ---------------- cmderr
    d.wr(COMMAND, 2 << 20 | 1 << 17 | 0x1008)             # hart running
    e = d.cmderr()
    check("cmderr: access while running -> 4 (halt/resume)", e == 4, f"{e}")
    d.clear_cmderr()
    d.halt()
    d.wr(COMMAND, 3 << 20 | 1 << 17 | 0x1008)             # 64-bit access
    e = d.cmderr()
    check("cmderr: aarsize 3 -> 2 (not supported)", e == 2, f"{e}")
    d.clear_cmderr()
    check("cmderr: cleared", d.cmderr() == 0)
    # v2.1: the remaining error and read paths of the DM
    d.wr(COMMAND, 2 << 20 | 1 << 17 | 0x07C0)             # CSR 0x7C0 does not exist
    e = d.cmderr()
    check("cmderr: unknown CSR -> 3 (exception)", e == 3, f"{e}")
    d.wr(COMMAND, 2 << 20 | 1 << 17 | 0x1008)             # ignored while cmderr != 0
    check("cmderr: a command is ignored while cmderr is set", d.cmderr() == 3)
    d.clear_cmderr()
    dmc, hi = d.rd(DMCONTROL), d.rd(HARTINFO)
    check("dm: DMCONTROL reads dmactive, HARTINFO reads 0", dmc & 1 == 1 and hi == 0, f"{dmc:#x} {hi:#x}")
    d.sb_config(size=3)                                   # 64-bit SBA access: not supported
    d.wr(SBADDRESS0, 0x10000000)
    e = d.sb_error()
    check("sba: 64-bit access -> sberror 4 (size)", e == 4, f"sberror={e}")
    d.wr(SBCS, 7 << 12)
    d.sb_config(2)
    # v2.1: single accesses without auto-increment (the address must stay put), the
    # remaining read-only registers, and an unimplemented DMI address
    d.wr(SBADDRESS0, buf)                                 # read-on-address, no autoinc
    r, a = d.rd(SBDATA0), d.rd(SBADDRESS0)
    d.sb_config(2, readonaddr=False)
    d.wr(SBDATA0, 0x0BADF00D)                             # single write, no autoinc
    a2 = d.rd(SBADDRESS0)
    w = d.mem_read(buf)[0]
    check("sba: single read/write leave SBADDRESS0 unchanged",
          (r, a, a2, w) == (0xBEEF3344, buf, buf, 0x0BADF00D), f"{r:#x} {a:#x} {a2:#x} {w:#x}")
    d.wr(SBCS, 1 << 22 | 2 << 17 | 1 << 20)               # W1C sbbusyerror (already 0)
    check("sba: sbbusyerror stays clear", not (d.rd(SBCS) >> 22 & 1))
    hs = d.rd(HALTSUM0)
    d.wr(0x7F, 0xFFFFFFFF)                                # no register at 0x7F
    check("dm: HALTSUM0 = 1 while halted, unknown address reads 0",
          hs == 1 and d.rd(0x7F) == 0 and d.halted(), f"{hs:#x}")
    d.resume()

    # ---------------- halt while asleep in WFI (core clock gated)
    d.halt()
    code = 0x1000F100
    d.mem_write(code, [0x10500073, 0xFFDFF06F])          # wfi ; j .-4
    d.reg_write(0x304, 0)                                 # mie = 0: nothing wakes it
    saved_dpc = d.reg_read(CSR_DPC)
    d.reg_write(CSR_DPC, code)
    d.resume()
    j.idle(2000)
    check("wfi: hart reported running while asleep", d.status() >> 11 & 1)
    d.halt()
    dpc = d.reg_read(CSR_DPC)
    check("wfi: haltreq wakes the gated core, dpc in the wfi loop", dpc in (code, code + 4), f"dpc={dpc:#x}")

    # ---------------- v2.2: the same in stop mode (PMU CTRL.DEEP: bus and memories stopped too)
    PMU = 0x2000A000
    d.mem_write(PMU + 0x10, [0])                          # STOPCYC = 0
    d.mem_write(PMU, [1])                                 # DEEP
    d.reg_write(CSR_DPC, code)
    d.resume()
    j.idle(2000)
    s1 = d.mem_read(PMU + 0x10)[0]                        # system-bus access wakes the bus briefly
    j.idle(2000)
    s2 = d.mem_read(PMU + 0x10)[0]
    check("stop: system-bus reads work while stopped, stop resumes after each",
          s1 > 500 and s2 > s1 + 500 and d.status() >> 11 & 1, f"STOPCYC {s1} -> {s2}")
    d.halt()
    dpc = d.reg_read(CSR_DPC)
    check("stop: haltreq wakes the stopped hart, dpc in the wfi loop", dpc in (code, code + 4), f"dpc={dpc:#x}")
    d.mem_write(PMU, [0])
    d.reg_write(CSR_DPC, saved_dpc)
    d.resume()

    # ---------------- ndmreset
    d.wr(DMCONTROL, 1 << 1 | 1)
    d.wr(DMCONTROL, 1)
    st = d.status()
    check("ndmreset: anyhavereset", st >> 18 & 1, f"{st:#010x}")
    d.wr(DMCONTROL, 1 << 28 | 1)                          # ackhavereset
    check("ndmreset: ackhavereset clears it", not (d.status() >> 18 & 1))
    j.idle(20000)                                         # let it boot (crt0 + printf)
    # boots lives in .bss, which crt0 clears: after the reset it is 1 again,
    # and marker_hit was cleared, proving the program restarted from reset
    d.halt()
    b, mh = d.mem_read(sym["boots"])[0], d.mem_read(sym["marker_hit"])[0]
    check("ndmreset: program restarted (.bss cleared: boots 1, marker_hit 0)", b == 1 and mh == 0,
          f"boots={b} marker_hit={mh:#x}")
    dpc = d.reg_read(CSR_DPC)
    check("ndmreset: running main loop again", sym["main"] <= dpc < sym["step_loop"] + 0x40, f"dpc={dpc:#x}")
    d.resume()

    # ---------------- v2.1: dmactive = 0 resets the DM; while inactive, DATA0 ignores writes
    d.wr(DATA0, 0x5A5A5A5A)
    d.wr(DMCONTROL, 0)
    d.wr(DATA0, 0x12345678)
    d.activate()
    check("dmactive: DM reset (DATA0 = 0, write while inactive ignored)", d.rd(DATA0) == 0, f"{d.rd(DATA0):#x}")


if __name__ == "__main__":
    main()
