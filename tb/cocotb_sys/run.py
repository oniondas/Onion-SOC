#!/usr/bin/env python3
"""Build the driver-test firmware and run the firmware-level cocotb tests.
Usage: tb/cocotb_sys/run.py        (log in tb/cocotb_sys/logs/)"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
TESTS = [("test_drivers", "sw/drvtest", "build/drvtest.hex")]
os.makedirs(os.path.join(HERE, "logs"), exist_ok=True)
ok = True
for mod, fw, hexf in TESTS:
    subprocess.run(["make", "-s", "-C", os.path.join(ROOT, "sw/bootrom")], check=True)
    subprocess.run(["make", "-s", "-C", os.path.join(ROOT, fw)], check=True, stdout=subprocess.DEVNULL)
    hexp = os.path.join(ROOT, fw, hexf)
    with open(os.path.join(HERE, "logs", mod + ".log"), "w") as log:
        p = subprocess.run(["make", "-s", f"MODULE={mod}", f"PLUSARGS=+sram={hexp}",
                            f"COCOTB_RESULTS_FILE=logs/{mod}.xml"], cwd=HERE, stdout=log, stderr=subprocess.STDOUT)
    txt = open(os.path.join(HERE, "logs", mod + ".log"), encoding="utf-8", errors="replace").read()
    good = p.returncode == 0 and "FAIL=0" in txt
    summary = [l.split("INFO", 1)[-1].strip() for l in txt.splitlines() if "firmware:" in l]
    print(f"{mod:14s} {'PASS' if good else 'FAIL'}  {summary[-1] if summary else ''}")
    ok &= good
sys.exit(0 if ok else 1)
