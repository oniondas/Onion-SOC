#!/usr/bin/env python3
"""Run every riscv-tests binary on the RTL (Verilator) and the Python ISS,
check pass/fail and compare the retirement traces instruction by instruction.
Writes build/isa_results.md and exits non-zero on any failure."""
import glob
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIM = os.path.join(ROOT, "tb/verilator", os.environ.get("SIM_OBJ", "obj_dir"), "Vsoc_top")
ROM = os.path.join(ROOT, "sw/bootrom/build/bootrom.hex")
sys.path.insert(0, os.path.join(ROOT, "model"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from iss import ISS                       # noqa: E402
from trace_compare import compare         # noqa: E402

out_dir = os.path.join(ROOT, "build/isa")
os.makedirs(out_dir, exist_ok=True)
rows = []
fails = 0
extra = sys.argv[1:]
for hexf in sorted(glob.glob(os.path.join(ROOT, "sw/tests/build/*.hex"))):
    name = os.path.basename(hexf)[:-4]
    rtl_tr = os.path.join(out_dir, name + ".rtl.trace")
    iss_tr = os.path.join(out_dir, name + ".iss.trace")
    args = [SIM, f"+sram={hexf}", f"+trace={rtl_tr}", "+max_cycles=200000"] + extra
    if "cov" in os.environ.get("SIM_OBJ", ""):
        args.append(f"+cov={os.path.join(out_dir, name + '.cov.dat')}")
    p = subprocess.run(args, capture_output=True, text=True)
    m = re.search(r"EXIT code=(\d+) after (\d+) cycles", p.stdout)
    perf = re.search(r"CPI=([\d.]+)", p.stdout)
    rtl_ok = p.returncode == 0 and m is not None
    iss = ISS()
    iss.load_hex(ROM, 0)
    iss.load_hex(hexf, 0x1000_0000)
    code = iss.run(1_000_000)
    with open(iss_tr, "w") as f:
        f.write("\n".join(iss.trace) + "\n")
    same, msg, n = compare(rtl_tr, iss_tr, drain=4)
    ok = rtl_ok and code == 0 and same
    fails += not ok
    rows.append((name, "PASS" if rtl_ok else "FAIL", "PASS" if code == 0 else "FAIL",
                 "match" if same else "MISMATCH", n, m.group(2) if m else "-",
                 perf.group(1) if perf else "-"))
    print(f"{name:20s} rtl={'PASS' if rtl_ok else 'FAIL'} iss={'PASS' if code == 0 else 'FAIL'} "
          f"trace={'match' if same else 'MISMATCH'} ({n} instr) cycles={m.group(2) if m else '-'}")
    if not same or not rtl_ok:
        print("   ", msg.replace("\n", "\n    "))
with open(os.path.join(ROOT, "build/isa_results.md"), "w") as f:
    f.write("| test | RTL | ISS | trace | instructions | cycles | CPI |\n|---|---|---|---|---|---|---|\n")
    for r in rows:
        f.write("| " + " | ".join(str(x) for x in r) + " |\n")
print(f"\n{len(rows) - fails}/{len(rows)} passed")
sys.exit(1 if fails else 0)
