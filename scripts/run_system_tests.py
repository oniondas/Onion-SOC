#!/usr/bin/env python3
"""System-level regression on the full SoC (Verilator):
  * riscv-tests rv32ui/rv32um with ISS trace comparison (run_isa_tests.py)
  * firmware demo (accelerator, interrupts, SPI, GPIO)
  * UART boot loader: demo image streamed over UART RX, checksum echoed, FENCE.I, run
  * CoreMark and Dhrystone (CPI / score extraction)
  * toggle test (sw/cov/toggle.c): drives every reachable data/address/counter bit 0->1->0
Set SIM_OBJ=obj_dir_cov to collect coverage into build/syscov/*.dat."""
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OBJ = os.environ.get("SIM_OBJ", "obj_dir")
SIM = os.path.join(ROOT, "tb/verilator", OBJ, "Vsoc_top")
COV = "cov" in OBJ
os.makedirs(os.path.join(ROOT, "build/syscov"), exist_ok=True)
results = {}


def run(name, args):
    if COV:
        args = args + [f"+cov={ROOT}/build/syscov/{name}.dat"]
    p = subprocess.run([SIM] + args, capture_output=True, text=True, cwd=ROOT, encoding="latin-1")
    with open(os.path.join(ROOT, "build", name + ".log"), "w") as f:
        f.write((p.stdout + p.stderr).encode("latin-1").decode("utf-8", "replace"))
    return p


ok_all = True
p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts/run_isa_tests.py")], capture_output=True,
                   text=True, env=dict(os.environ))
summary = p.stdout.strip().splitlines()[-1]
results["riscv-tests"] = summary
ok_all &= p.returncode == 0

# v2.1: the profiling hooks used for the v2.1 analysis (docs/v2.1/late_branches.md): +mplog lists
# every mispredict ([mp]) and load-use stall ([lu]); +cglog prints each clock gate's enabled/total
# cycles ([cg]) at the end. Run on the late-branch test, which has both kinds of events.
p = run("diag_logs", ["+sram=sw/tests/build/onion-late_branch.hex", "+max_cycles=200000", "+mplog", "+cglog"])
dl = {k: p.stdout.count(k) for k in ("[mp] ", "[lu] ", "[cg] ")}
# The FPGA-style model (ONION_NO_CG) has no clock gates, so it prints no [cg] lines.
need = ("[mp] ", "[lu] ") if "nocg" in OBJ else tuple(dl)
results["profiling logs"] = ("PASS" if p.returncode == 0 and all(dl[k] for k in need) else "FAIL") + \
    f" ({dl['[mp] ']} mispredicts, {dl['[lu] ']} load-use stalls, {dl['[cg] ']} clock gates)"
ok_all &= results["profiling logs"].startswith("PASS")

p = run("demo", ["+sram=sw/demo/build/demo.hex", "+uart_div=4", "+max_cycles=5000000"])
results["demo"] = "PASS" if p.returncode == 0 and "DEMO PASSED" in p.stdout else "FAIL"
ok_all &= results["demo"] == "PASS"
m = re.search(r"speed-up : (\S+)x end-to-end, (\d+)x engine-only", p.stdout)
if m:
    results["accel speed-up"] = f"{m.group(1)}x end-to-end, {m.group(2)}x engine"

subprocess.run(["make", "-s", "-C", os.path.join(ROOT, "sw/v2demo")], capture_output=True)
p = run("v2_periph", ["+sram=sw/v2demo/build/v2demo.hex", "+uart_div=4", "+max_cycles=8000000"])
pw = re.search(r"pwm ch0 \(interior pulses\): (\d+) high (\d+)\.\.(\d+) clk, (\d+) low-side (\d+)\.\.(\d+) clk, "
               r"(\d+) dead gaps (\d+)\.\.(\d+) clk, overlap (\d+)", p.stdout)
pwm_ok = bool(pw) and pw.group(2, 3, 5, 6, 8, 9, 10) == ("27", "27", "67", "67", "3", "3", "0")
i2c_ok = "i2c eeprom: 8 bytes written, 8 bytes read" in p.stdout
v2ok = p.returncode == 0 and "V2 PERIPHERALS PASSED" in p.stdout and pwm_ok and i2c_ok
fir = re.search(r"FIR speed-up: (\S+)x end-to-end with DMA", p.stdout)
fir21 = re.search(r"FIR speed-up v2.1: (\S+)x", p.stdout)
results["v2 peripherals"] = ("PASS" if v2ok else "FAIL") + \
    f" (WDT x2 resets, I2C EEPROM, PWM pins {'ok' if pwm_ok else 'BAD'}, DMA; FIR {fir.group(1) if fir else '?'}x with DMA, {fir21.group(1) if fir21 else '?'}x scratchpad+packed)"
ok_all &= v2ok

# v2.2 CLIC: latency, nesting, tail chaining, threshold, mnlbits, timer, WFI, table fault, MRET vectoring
subprocess.run(["make", "-s", "-C", os.path.join(ROOT, "sw/clictest")], capture_output=True)
p = run("clic", ["+sram=sw/clictest/build/clictest.hex", "+uart_div=4", "+max_cycles=3000000"])
lat = re.search(r"vectored (\d+) cycles, common entry (\d+) cycles", p.stdout)
cok = p.returncode == 0 and "CLIC TEST PASSED" in p.stdout
results["clic"] = ("PASS" if cok else "FAIL") + \
    f" ({p.stdout.count('[PASS]')} checks; latency {lat.group(1) if lat else '?'} vectored, {lat.group(2) if lat else '?'} common entry)"
ok_all &= cok

# v2.2 PMU: sleep, stop (PWM frozen, STOPCYC), DMA hold-off, clock enables, sleep-on-exit, watchdog in stop
subprocess.run(["make", "-s", "-C", os.path.join(ROOT, "sw/pmutest")], capture_output=True)
p = run("pmu", ["+sram=sw/pmutest/build/pmutest.hex", "+uart_div=4", "+max_cycles=3000000"])
pok = p.returncode == 0 and "PMU TEST PASSED" in p.stdout
st = re.search(r"STOPCYC (\d+), STATUS \w+, wake latency (\d+) \(sleep: (\d+)\)", p.stdout)
results["pmu"] = ("PASS" if pok else "FAIL") + f" ({p.stdout.count('[PASS]')} checks" + \
    (f"; wake latency stop {st.group(2)} / sleep {st.group(3)} cycles)" if st else ")")
ok_all &= pok

# v2.2 packed SIMD: int8 dot, Q15 FIR, int8 FC layer vs RV32IM and the accelerator, all bit-exact
subprocess.run(["make", "-s", "-C", os.path.join(ROOT, "sw/simdbench")], capture_output=True)
p = run("simd", ["+sram=sw/simdbench/build/simdbench.hex", "+uart_div=4", "+max_cycles=3000000"])
sok = p.returncode == 0 and "SIMD BENCH PASSED" in p.stdout
sp = {k: re.search(k + r": SIMD (\S+)x", p.stdout) for k in ("dot64", "dot256", "fir", "fc")}
results["simd"] = ("PASS" if sok else "FAIL") + f" ({p.stdout.count('[PASS]')} checks; SIMD vs RV32IM: " + \
    ", ".join(f"{k} {m.group(1) if m else '?'}x" for k, m in sp.items()) + ")"
ok_all &= sok

# v2.2 tiny ML: int8 MNIST CNN, RV32IM vs SIMD, every logit vs the Python golden model
# (4 of the 40 embedded test images here; sw/tinyml's default build runs all 40)
subprocess.run(["make", "-s", "-C", os.path.join(ROOT, "sw/tinyml"), "quick"], capture_output=True)
p = run("tinyml", ["+sram=sw/tinyml/build-quick/tinyml.hex", "+uart_div=4", "+max_cycles=20000000"])
tok = p.returncode == 0 and "TINYML PASSED" in p.stdout
m = re.search(r"speedup (\S+)x", p.stdout)
results["tiny ML"] = ("PASS" if tok else "FAIL") + f" (MNIST CNN bit-exact; SIMD {m.group(1) if m else '?'}x)"
ok_all &= tok

# JTAG debug: OpenOCD-style bit-banging of the TAP/DTM/DM against the running SoC
gdb = ["--gdb"] if shutil.which("openocd") and shutil.which("gdb-multiarch") else []
p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts/debug_test.py")] + gdb,
                   capture_output=True, text=True, cwd=ROOT)
npass = p.stdout.count("  PASS  ")
results["jtag debug"] = ("PASS" if p.returncode == 0 else "FAIL") + \
    f" ({npass} checks{', incl. OpenOCD+GDB' if gdb else ''})"
ok_all &= p.returncode == 0

p = run("toggle", ["+sram=sw/cov/build/toggle.hex", "+uart_div=4", "+max_cycles=5000000"])
results["toggle test"] = "PASS" if p.returncode == 0 and "TOGGLE TEST PASSED" in p.stdout else "FAIL"
ok_all &= results["toggle test"] == "PASS"

binf = os.path.join(ROOT, "build/boot/demo_867.bin")
if not os.path.exists(binf) or os.path.getmtime(binf) < os.path.getmtime(os.path.join(ROOT, "sw/demo/main.c")):
    # demo image for the UART boot test: same source, UART divider for 115200 Bd at 100 MHz
    os.makedirs(os.path.dirname(binf), exist_ok=True)
    c = os.path.join(ROOT, "sw/common")
    elf = binf[:-4] + ".elf"
    subprocess.run(["riscv64-unknown-elf-gcc", "-march=rv32im_zicsr", "-mabi=ilp32", "-O2", "-ffreestanding",
                    "-nostdlib", "-nostartfiles", f"-I{c}", "-DUART_DIV=867", f"-T{c}/link.ld",
                    f"{c}/crt0.S", f"{c}/lib.c", os.path.join(ROOT, "sw/demo/main.c"), "-lgcc", "-o", elf],
                   check=True, capture_output=True)
    subprocess.run(["riscv64-unknown-elf-objcopy", "-O", "binary", elf, binf], check=True)
if os.path.exists(binf):
    p = run("uart_boot", ["+gpio0=1", f"+uart_load={binf}", "+uart_div=867", "+max_cycles=120000000"])
    data = open(binf, "rb").read()
    csum = sum(data) & 0xFFFF_FFFF
    out = p.stdout.encode("latin-1", "replace") if isinstance(p.stdout, str) else p.stdout
    i = p.stdout.find("OSOC\n")
    echoed = p.stdout[i + 5:i + 9].encode("latin-1") if i >= 0 else b""
    good = len(echoed) == 4 and int.from_bytes(echoed, "little") == csum
    results["uart boot"] = "PASS" if (p.returncode == 0 and good and "DEMO PASSED" in p.stdout) else "FAIL"
    ok_all &= results["uart boot"] == "PASS"

for bench, hexf, pat in [("coremark", "sw/bench/coremark/build/coremark.hex", r"CoreMark/MHz=([\d.]+)"),
                         ("dhrystone", "sw/bench/dhrystone/build/dhrystone.hex", r"DMIPS/MHz=([\d.]+)")]:
    p = run(bench, [f"+sram={hexf}", "+uart_div=4", "+max_cycles=100000000"])
    sc = re.search(pat, p.stdout)
    cpi = re.search(r"ONION: CPI=([\d.]+)", p.stdout)
    perf = re.findall(r"\[perf\].*", p.stdout)
    results[bench] = f"{'PASS' if p.returncode == 0 else 'FAIL'} score={sc.group(1) if sc else '?'} " \
                     f"CPI={cpi.group(1) if cpi else '?'} | " + " | ".join(perf)
    ok_all &= p.returncode == 0

for k, v in results.items():
    print(f"{k:14s} {v}")
sys.exit(0 if ok_all else 1)
