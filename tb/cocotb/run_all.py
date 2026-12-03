#!/usr/bin/env python3
"""Run every cocotb unit test (Verilator, with coverage) and summarise.
Usage: run_all.py [test ...]"""
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
TESTS = [
    # (module, toplevel, extra sources, params)
    ("test_alu", "alu", "", ""),
    ("test_mdu", "mdu", "", ""),
    ("test_mul", "mul", "", ""),
    ("test_bmu", "bmu", "", ""),
    ("test_simd", "simd", "", ""),
    ("test_regfile", "regfile", "", ""),
    ("test_decoder", "decoder_wrap", "wrappers/decoder_wrap.sv", ""),
    ("test_bpred", "bpred", "", ""),
    ("test_icache", "icache", "", ""),
    ("test_dcache", "dcache", "", ""),
    ("test_xbar", "xbar_wrap", "wrappers/xbar_wrap.sv", ""),
    ("test_uart", "uart", "", ""),
    ("test_gpio", "gpio", "", ""),
    ("test_timer", "timer", "", ""),
    ("test_spi", "spi", "", ""),
    ("test_i2c", "i2c", "", ""),
    ("test_pwm", "pwm", "", ""),
    ("test_wdt", "wdt", "", ""),
    ("test_dma", "dma", "", ""),
    ("test_jtag_dtm", "jtag_dtm", "", ""),
    ("test_intc", "intc", "", ""),
    ("test_pmp", "pmp", "", ""),
    ("test_clic", "clic", "", ""),
    ("test_pmu", "pmu", "", ""),
    ("test_accel", "mac_accel", "", ""),
    ("test_fifo", "fifo", "", ""),
]
sel = sys.argv[1:]
os.makedirs(os.path.join(HERE, "cov"), exist_ok=True)
os.makedirs(os.path.join(HERE, "logs"), exist_ok=True)
summary = []
for mod, top, extra, params in TESTS:
    if sel and mod not in sel:
        continue
    srcs = " ".join(os.path.join(HERE, e) for e in extra.split()) if extra else ""
    cmd = ["make", "-s", f"MODULE={mod}", f"TOPLEVEL={top}", f"EXTRA_SOURCES={srcs}",
           f"COCOTB_RESULTS_FILE=logs/{mod}.xml"]
    if params:
        cmd.append(f"PARAMS={params}")
    with open(os.path.join(HERE, "logs", mod + ".log"), "w") as log:
        p = subprocess.run(cmd, cwd=HERE, stdout=log, stderr=subprocess.STDOUT)
    if os.path.exists(os.path.join(HERE, "coverage.dat")):
        os.replace(os.path.join(HERE, "coverage.dat"), os.path.join(HERE, "cov", mod + ".dat"))
    npass = nfail = 0
    xmlf = os.path.join(HERE, "logs", mod + ".xml")
    if os.path.exists(xmlf):
        for tc in ET.parse(xmlf).getroot().iter("testcase"):
            if tc.find("failure") is not None or tc.find("error") is not None:
                nfail += 1
            else:
                npass += 1
    ok = p.returncode == 0 and nfail == 0 and npass > 0
    summary.append((mod, top, npass, nfail, ok))
    print(f"{mod:16s} {top:14s} pass={npass} fail={nfail} {'OK' if ok else 'FAILED'}", flush=True)
with open(os.path.join(HERE, "logs", "summary.md"), "w") as f:
    f.write("| test | DUT | passed | failed | status |\n|---|---|---|---|---|\n")
    for m, t, a, b, ok in summary:
        f.write(f"| {m} | {t} | {a} | {b} | {'PASS' if ok else 'FAIL'} |\n")
sys.exit(0 if all(s[4] for s in summary) else 1)
