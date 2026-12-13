#!/usr/bin/env python3
"""Build the firmware images and run the firmware-level cocotb tests.
Usage: tb/cocotb_sys/run.py [test ...]   (logs in tb/cocotb_sys/logs/)
  tests: drivers  rtosbench  rtosbench_rel  rtosdemo   (default: all)
The clock is generated inside the simulator (CLK_INTERNAL=1, Verilator --timing),
about 10x faster than a cocotb Python clock."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
#        name            cocotb module     firmware        make target  image
ALL = [("drivers",       "test_drivers",   "sw/drvtest",   "all",       "build/drvtest.hex"),
       ("rtosbench",     "test_rtosbench", "sw/rtosbench", "all",       "build/rtosbench.hex"),
       ("rtosbench_rel", "test_rtosbench", "sw/rtosbench", "release",   "build-rel/rtosbench.hex"),
       ("rtosdemo",      "test_rtosdemo",  "sw/rtosdemo",  "all",       "build/rtosdemo.hex")]
TESTS = [t for t in ALL if len(sys.argv) < 2 or t[0] in sys.argv[1:]]
os.makedirs(os.path.join(HERE, "logs"), exist_ok=True)
subprocess.run(["make", "-s", "-C", os.path.join(ROOT, "sw/bootrom")], check=True)
ok = True
for name, mod, fw, target, hexf in TESTS:
    subprocess.run(["make", "-s", "-C", os.path.join(ROOT, fw), target], check=True, stdout=subprocess.DEVNULL)
    hexp = os.path.join(ROOT, fw, hexf)
    logf = os.path.join(HERE, "logs", name + ".log")
    env = dict(os.environ, RESULTS_NAME=name)
    with open(logf, "w") as log:
        p = subprocess.run(["make", "-s", "CLK_INTERNAL=1", f"MODULE={mod}", f"PLUSARGS=+sram={hexp}",
                            f"COCOTB_RESULTS_FILE=logs/{name}.xml"], cwd=HERE, stdout=log, stderr=subprocess.STDOUT, env=env)
    txt = open(logf, encoding="utf-8", errors="replace").read()
    good = p.returncode == 0 and "FAIL=0" in txt
    summary = [l.split("INFO", 1)[-1].strip() for l in txt.splitlines() if "firmware:" in l]
    print(f"{name:14s} {'PASS' if good else 'FAIL'}  {summary[-1] if summary else ''}")
    ok &= good
sys.exit(0 if ok else 1)
