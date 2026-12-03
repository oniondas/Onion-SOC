#!/usr/bin/env python3
"""Generate the v2.2 state-machine diagrams with Graphviz into docs/figures/v2.2/.

    python3 docs/figures/fsms_v22.py        (needs the `dot` binary)

Same style as fsms.py. Kept separate so regenerating v2.2 does not rewrite the older
figures (a different Graphviz version lays them out slightly differently).
State names and conditions are taken from the RTL named in each title.
"""
import os
import re
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "v2.2")
SRC = os.path.join(HERE, "dot")
os.makedirs(OUT, exist_ok=True)
DOT = os.environ.get("DOT", "dot").split()

FONT = "Inter, Helvetica, Arial, sans-serif"
HEAD = f"""  graph [fontname="{FONT}", fontsize=15, labelloc=t, nodesep=0.5, ranksep=0.6, pad=0.35,
         bgcolor=white, fontcolor="#1f2328"];
  node  [fontname="{FONT}", fontsize=11, shape=box, style="rounded,filled", fillcolor="#f6f8fa", color="#3d444d",
         penwidth=1.3, margin="0.18,0.08", fontcolor="#1f2328"];
  edge  [fontname="JetBrains Mono, DejaVu Sans Mono, monospace", fontsize=9, color="#3d444d", fontcolor="#1f2328",
         arrowsize=0.7, penwidth=1.1];
  __reset [shape=point, width=0.11, fillcolor="#d55e00", color="#d55e00", label=""];
"""


def run_dot(path, out):
    subprocess.run(DOT + ["-Tsvg", path, "-o", out], check=True)
    with open(out) as f:
        svg = f.read()
    m = re.search(r'viewBox="[\d.\-]+ [\d.\-]+ ([\d.]+) ([\d.]+)"', svg)
    svg = re.sub(r'<svg width="[\d.]+pt" height="[\d.]+pt"', f'<svg width="{m.group(1)}" height="{m.group(2)}"',
                 svg, count=1)
    svg = svg.replace('<g id="graph0"', '<style>.edge text { paint-order: stroke; stroke: #ffffff; '
                      'stroke-width: 3px; stroke-linejoin: round; }</style>\n<g id="graph0"', 1)
    with open(out, "w") as f:
        f.write(svg)


def fsm(name, title, reset, states, edges, rankdir="LR"):
    lines = [f'digraph {name} {{', HEAD, f'  graph [label="{title}\\n ", rankdir={rankdir}];']
    for sid, lbl in states:
        extra = ', color="#d55e00", penwidth=1.8' if sid == reset else ""
        lines.append(f'  {sid} [label="{lbl}"{extra}];')
    lines.append(f'  __reset -> {reset} [label=" rst", color="#d55e00", fontcolor="#d55e00"];')
    for e in edges:
        src, dst, lbl = e[:3]
        attrs = e[3] if len(e) > 3 else ""
        lines.append(f'  {src} -> {dst} [label=" {lbl} "{", " + attrs if attrs else ""}];')
    lines.append("}")
    path = os.path.join(SRC, name + ".dot")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    run_dot(path, os.path.join(OUT, name + ".svg"))
    print("wrote", os.path.join(OUT, name + ".svg"))


# rtl/core/csr.sv: priv_m, mpp_m, mprv (v2.2)
fsm("fsm_priv", "privilege mode (rtl/core/csr.sv)", "M",
    [("M", "M\\nall CSRs, MRET, WFI\\nunlocked PMP entries ignored\\nloads/stores at MPP if MPRV = 1"),
     ("U", "U\\nuser CSRs only (counters per mcounteren)\\nPMP checks every access\\nno match → denied")],
    [("M", "U", "MRET ∧ MPP = U\\n/ MPP ← U, MPRV ← 0"),
     ("U", "M", "trap: exception, ECALL (8), interrupt\\n/ MPP ← U, mepc, mcause"),
     ("M", "M", "trap / MPP ← M\\nMRET ∧ MPP = M"),
     ("U", "U", "MRET, or WFI with TW = 1\\n→ illegal instruction (trap to M)", 'style=dashed')])

# rtl/periph/pmu.sv (stop_q), rtl/core/core.sv (sleep_q) (v2.2)
fsm("fsm_pmu", "sleep and stop (rtl/core/core.sv sleep_q, rtl/periph/pmu.sv stop_q)", "RUN",
    [("RUN", "RUN\\nsleep_q = 0, stop_q = 0"),
     ("SLEEP", "SLEEP\\nsleep_q = 1: core clock off\\nbus, memories, peripherals run"),
     ("HELD", "SLEEP, held off\\nDEEP but dma_busy\\nSTATUS.HELDOFF ← 1"),
     ("STOP", "STOP\\nstop_q = 1: sclk and\\nstop-domain block clocks off\\nSTOPCYC counts")],
    [("RUN", "SLEEP", "WFI ∧ ¬wake ∧ ¬haltreq\\nor MRET to base level ∧ SLEEPONEXIT"),
     ("SLEEP", "RUN", "wake ∨ haltreq\\n/ WAKES++"),
     ("SLEEP", "STOP", "DEEP ∧ ¬wake ∧ ¬debug ∧ ¬dma_busy"),
     ("SLEEP", "HELD", "DEEP ∧ dma_busy"),
     ("HELD", "STOP", "¬dma_busy"),
     ("STOP", "RUN", "wake ∨ haltreq\\n(gate opens on the same edge)"),
     ("STOP", "SLEEP", "debugger bus access\\n(bus wakes, core stays asleep;\\nstop again afterwards)")])

# rtl/core/core.sv vf_* (v2.2): CLIC hardware vectoring through the mtvt table
fsm("fsm_clic_vec", "CLIC hardware vectoring (rtl/core/core.sv, vf_*)", "IDLE",
    [("IDLE", "IDLE\\nnormal fetch"),
     ("ARM", "ARM (vf_arm_q)\\nfetch redirected to\\nmtvt + 4·id"),
     ("WAIT", "WAIT (vf_wait_q)\\ntable word in IF;\\nnot issued as an instruction"),
     ("GO", "GO (vf_go_q)\\nfetch ← vf_tgt_q\\n(the handler)"),
     ("DEAD", "FAULT (vf_dead_q)\\nfault NOP to EX:\\ncause 1, mepc = table entry,\\nmcause.minhv = 1")],
    [("IDLE", "ARM", "trap ∧ ¬exc ∧ shv\\nor MRET ∧ minhv"),
     ("ARM", "WAIT", ""),
     ("WAIT", "WAIT", "¬fetch_ok (I-cache miss)"),
     ("WAIT", "GO", "fetch_ok ∧ ¬fault\\n/ vf_tgt_q ← word & ~1"),
     ("WAIT", "DEAD", "fetch_ok ∧ fault (PMP X)"),
     ("GO", "IDLE", ""),
     ("DEAD", "IDLE", "MEM or EX redirect"),
     ("WAIT", "IDLE", "MEM or EX redirect", 'style=dashed')])
