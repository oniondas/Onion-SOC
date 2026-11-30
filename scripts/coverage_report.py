#!/usr/bin/env python3
"""Merge Verilator coverage from all runs; per-RTL-file line/branch and toggle coverage.

Sources merged (whatever exists):
  tb/cocotb/cov/*.dat        unit tests (cocotb, Verilator --coverage-line --coverage-toggle)
  build/syscov/*.dat         system tests (demo, CoreMark, Dhrystone, UART boot)
  build/isa/*.cov.dat        riscv-tests (SIM_OBJ=obj_dir_cov scripts/run_isa_tests.py)

Each coverage point is identified by (type, file, line, column, object) WITHOUT the instance
hierarchy, so the same RTL statement exercised by a unit test (top = the module) and by the
SoC test (top = soc_top) is one point. A point is covered if any run hit it.
"line" = Verilator v_line + v_branch points (statement blocks and if/case arms).
"toggle" = every bit of every signal seen both 0→1 and 1→0 (Verilator counts a toggle point
as hit only when the bit toggled).
Output: build/coverage.md
"""
import fnmatch, glob, os, re, sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from toggle_exclusions import RULES

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
os.chdir(ROOT)
dats = sorted(glob.glob("tb/cocotb/cov/*.dat") + glob.glob("build/syscov/*.dat")
              + glob.glob("build/isa/*.cov.dat"))
if not dats:
    sys.exit("no coverage .dat files found")

pts = {}                       # key -> max count
rec = re.compile(r"^C '(.*)' (\d+)$")
for d in dats:
    for ln in open(d, encoding="latin-1"):
        m = rec.match(ln.rstrip("\n"))
        if not m:
            continue
        fields = dict(kv.split("\x02", 1) for kv in m.group(1).split("\x01")[1:])
        f = os.path.relpath(fields.get("f", ""), ROOT)
        if not f.startswith("rtl/"):
            continue
        typ = fields.get("page", "").split("/")[0]
        key = (typ, f, fields.get("l"), fields.get("n"), fields.get("o"))
        pts[key] = max(pts.get(key, 0), int(m.group(2)))

def excluded(f, o):
    """Rule index if this untoggled point is constant by construction (toggle_exclusions.py)."""
    m = re.match(r"(.*?)(?:\[(\d+)\])?$", o or "")
    sig, bit = m.group(1), int(m.group(2)) if m.group(2) else 0
    for i, (globs, rx, bits, _) in enumerate(RULES):
        if any(fnmatch.fnmatch(f, g) for g in globs.split()) and re.search(rx, sig) \
                and (bits is None or bit in bits):
            return i
    return None

stat = defaultdict(lambda: {"line": [0, 0], "toggle": [0, 0], "togx": [0, 0], "miss": set()})
rule_hits = defaultdict(int)
for (typ, f, l, n, o), c in pts.items():
    kind = "toggle" if typ == "v_toggle" else "line"
    s = stat[f][kind]
    s[1] += 1
    if c > 0:
        s[0] += 1
    elif kind == "line":
        stat[f]["miss"].add(int(l))
    if kind == "toggle":
        x = None if c > 0 else excluded(f, o)
        if x is None:
            stat[f]["togx"][1] += 1
            stat[f]["togx"][0] += c > 0
        else:
            rule_hits[x] += 1

def pct(a):
    return f"{100.0 * a[0] / a[1]:.1f} %" if a[1] else "–"

out = ["| RTL file | line+branch | points | toggle (raw) | toggle (excl.) | uncovered lines |",
       "|---|---|---|---|---|---|"]
T = {"line": [0, 0], "toggle": [0, 0], "togx": [0, 0]}
for f in sorted(stat):
    s = stat[f]
    for k in T:
        T[k][0] += s[k][0]; T[k][1] += s[k][1]
    miss = sorted(s["miss"])
    ms = ", ".join(map(str, miss[:14])) + (" …" if len(miss) > 14 else "")
    out.append(f"| `{f}` | {pct(s['line'])} | {s['line'][0]}/{s['line'][1]} | {pct(s['toggle'])} | "
               f"{pct(s['togx'])} | {ms} |")
out.append(f"| **total** | **{pct(T['line'])}** | {T['line'][0]}/{T['line'][1]} | **{pct(T['toggle'])}** "
           f"({T['toggle'][0]}/{T['toggle'][1]}) | **{pct(T['togx'])}** ({T['togx'][0]}/{T['togx'][1]}) | |")
out.append("")
out.append(f"Merged from {len(dats)} coverage files "
           f"({len(glob.glob('tb/cocotb/cov/*.dat'))} unit, {len(glob.glob('build/syscov/*.dat'))} system, "
           f"{len(glob.glob('build/isa/*.cov.dat'))} riscv-tests).")
out.append("")
out.append("Toggle exclusions (scripts/toggle_exclusions.py): untoggled bits that are constant by "
           "construction. Only untoggled points are ever excluded.")
out.append("")
out.append("| points | where | why |")
out.append("|---|---|---|")
for i, (globs, rx, bits, why) in enumerate(RULES):
    if rule_hits[i]:
        out.append(f"| {rule_hits[i]} | `{rx.strip('^$')}` in {globs.replace('rtl/', '')} | {why} |")
md = "\n".join(out) + "\n"
open("build/coverage.md", "w").write(md)
print(md)
