#!/usr/bin/env python3
"""Make the v2.2 waveform figures from real simulation dumps, not by hand.

    python3 scripts/waves_v22.py          # writes docs/figures/wave/v22_*.json
    make -C docs/figures                  # renders them (wavedrom) like every other wave

For each figure it runs the Verilator system model with VCD tracing (tb/verilator,
TRACE=vcd, built on demand), keeps only the signals the figure needs (the VCD is parsed as
a stream and deleted afterwards: a full-SoC dump is ~12 KB per cycle), finds the event by a
fixed rule, and writes a WaveDrom JSON of the cycles around it. The rule and the cycle
numbers go into the figure's footer, so every cell can be checked against the run.

Cycle k is the state just after the k-th rising edge of clk. A gated clock is drawn as a
pulse in cycle k when it also rose on that edge.
"""
import bisect
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SIM = os.path.join(ROOT, "tb/verilator/obj_dir_tracevcd/Vsoc_top")
OUT = os.path.join(ROOT, "docs/figures/wave")
P = "TOP.soc_top."
CLOCKS = {"sclk", "aclk", "pwm_clk", "u_core.cclk"}
# packed pipeline registers (rtl/core/core.sv): {valid, pc[31:0], instr[31:0], ...}, MSB first
WIDTH = {"d_q": 101, "e_q": 310, "m_q": 250, "w_q": 103}
STAGES = ["IF", "ID", "EX", "MEM", "WB"]


# ------------------------------------------------------------------------------- VCD input
def simulate(hexfile, sigs, plus=()):
    """Run the model with a VCD dump, return {signal: [(time, value), ...]} for sigs."""
    if not os.path.exists(SIM):
        subprocess.run(["make", "TRACE=vcd"], cwd=os.path.join(ROOT, "tb/verilator"), check=True,
                       stdout=subprocess.DEVNULL)
    with tempfile.TemporaryDirectory() as tmp:
        vcd = os.path.join(tmp, "w.vcd")
        subprocess.run([SIM, f"+sram={hexfile}", "+uart_div=4", "+max_cycles=3000000", "+wave",
                        f"+wave_file={vcd}", *plus], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
        return parse(vcd, sigs)


def parse(path, sigs):
    want = {P + s: s for s in sigs}
    scope, codes, data = [], {}, {s: [] for s in sigs}
    with open(path) as f:
        for line in f:
            tok = line.split()
            if not tok:
                continue
            if tok[0] == "$scope":
                scope.append(tok[2])
            elif tok[0] == "$upscope":
                scope.pop()
            elif tok[0] == "$var":
                p = ".".join(scope + [tok[4]])
                if p in want:
                    codes.setdefault(tok[3], []).append(want[p])
            elif tok[0] == "$enddefinitions":
                break
        missing = set(sigs) - {s for v in codes.values() for s in v}
        if missing:
            sys.exit(f"signals not in the dump: {sorted(missing)}")
        t = 0
        for line in f:
            c = line[0]
            if c == "#":
                t = int(line[1:])
                continue
            if c == "b":
                v, code = line[1:].split()
            elif c in "01xz":
                v, code = c, line[1:].strip()
            else:
                continue
            for s in codes.get(code, ()):
                data[s].append((t, v))
    return data


def rises(ch):
    out, prev = [], "0"
    for t, v in ch:
        if prev == "0" and v == "1":
            out.append(t)
        prev = v
    return out


def cycles(data):
    """One dict per clk cycle: every signal sampled just after the edge (ints, or None if x)."""
    clk = rises(data["clk"])
    times = {k: [c[0] for c in v] for k, v in data.items()}
    edges = {k: set(rises(data[k])) for k in CLOCKS if k in data}
    rows = []
    for t in clk:
        r = {}
        for k, ch in data.items():
            if k == "clk":
                continue
            if k in edges:
                r[k] = int(t in edges[k])
                continue
            i = bisect.bisect_right(times[k], t + 1) - 1
            v = ch[i][1] if i >= 0 else "x"
            r[k] = int(v, 2) if all(c in "01" for c in v) else None
        rows.append(r)
    return rows


def stage(r, name):
    """(valid, pc) of a pipeline register; IF is pc_f (always 'valid')."""
    if name == "IF":
        return 1, r["u_core.pc_f"]
    reg = {"ID": "d_q", "EX": "e_q", "MEM": "m_q", "WB": "w_q"}[name]
    v = r["u_core." + reg]
    w = WIDTH[reg]
    return (v >> (w - 1)) & 1, (v >> (w - 33)) & 0xFFFF_FFFF


def bit_from_top(r, reg, off):
    return (r["u_core." + reg] >> (WIDTH[reg] - 1 - off)) & 1


def disasm(elf):
    out = subprocess.run(["riscv64-unknown-elf-objdump", "-d", elf], capture_output=True,
                         text=True, check=True).stdout
    m = {}
    for ln in out.splitlines():
        p = ln.split("\t")
        if len(p) >= 3 and p[0].strip().endswith(":"):
            try:
                a = int(p[0].strip()[:-1], 16)
            except ValueError:
                continue
            ins = " ".join(x.strip() for x in p[2:4]).split("#")[0].split("<")[0].strip()
            m[a] = " ".join(ins.split())
    return m


def symbol(elf, name):
    out = subprocess.run(["riscv64-unknown-elf-nm", elf], capture_output=True, text=True, check=True).stdout
    return next(int(ln.split()[0], 16) for ln in out.splitlines() if ln.split()[-1] == name)


# ------------------------------------------------------------------------------- WaveDrom
def clock(rows, key, prev=None):
    """'p' for a cycle whose edge the clock had, 'l' (held low) otherwise."""
    if not key:
        return "p" + "." * (len(rows) - 1)
    s = ""
    for r in rows:
        c = "p" if r[key] else "l"
        s += "." if c == prev else c
        prev = c
    return s


def bit(vals, prev=None):
    s = ""
    for v in vals:
        c = "x" if v is None else str(v)
        s += "." if c == prev else c
        prev = c
    return s


def data(vals):
    """vals: list of labels (None = don't care). Repeated labels extend the cell."""
    s, d, prev = "", [], object()
    for v in vals:
        if v is None:
            s += "x" if prev is not None else "."
        elif v == prev:
            s += "."
        else:
            s += "="
            d.append(v)
        prev = v
    return {"wave": s, "data": d}


def pipeline(rows, name):
    """Per-instruction rows: which stage each instruction occupies in each cycle. An
    instruction that leaves the pipeline anywhere but WB was flushed."""
    insts = []          # dict(pc, cells, cur stage index, alive)
    n = len(rows)
    for k, r in enumerate(rows):
        seen = set()
        for si in range(4, -1, -1):
            v, pc = stage(r, STAGES[si])
            if not v:
                continue
            # the same instruction stays (stall) or moves one stage on
            cand = [i for i in insts if i["alive"] and i["pc"] == pc and i["cur"] in (si, si - 1)
                    and id(i) not in seen]
            if cand:
                ins = cand[0]
            else:
                if si != 0 and k != 0:
                    continue    # appears mid-pipe outside the window start: ignore
                ins = dict(pc=pc, cells=[None] * n, cur=si, alive=True)
                insts.append(ins)
            prev = ins["cells"][k - 1] if k else None
            ins["cells"][k] = STAGES[si] + ("*" if prev and prev.rstrip("*") == STAGES[si] else "")
            ins["cur"] = si
            seen.add(id(ins))
        for i in insts:
            if i["alive"] and id(i) not in seen:
                i["alive"] = False
                if i["cur"] == 3:              # left from MEM: the MEM-stage trap itself
                    i["cells"][k - 1] = "MEM: trap"
                elif i["cur"] != 4:
                    i["cells"][k] = "flushed"
    # drop instructions that never left IF (refetches of a stalled pc)
    # and instructions already past EX when the window opens (context only, not the story)
    out = [i for i in insts if any(c and c not in ("IF", "IF*") for c in i["cells"])
           and next(c for c in i["cells"] if c).rstrip("*") in ("IF", "ID", "EX")]
    return [{"name": name(i["pc"]), **data(i["cells"])} for i in out]


def save(fname, signal, head, foot, hscale=2):
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, fname + ".json")
    with open(path, "w") as f:
        json.dump({"signal": signal, "head": {"text": head}, "foot": {"text": foot},
                   "config": {"hscale": hscale}}, f, indent=1, ensure_ascii=False)
    print("wrote", os.path.relpath(path, ROOT))


# ------------------------------------------------------------------------------- figures
PIPE = ["clk", "u_core.pc_f", "u_core.d_q", "u_core.e_q", "u_core.m_q", "u_core.w_q"]
PM4ADDA = 0x8cc5d6bb


def simd_accum():
    elf = "sw/tests/build/onion-simd.elf"
    dis = disasm(elf)
    rows = cycles(simulate("sw/tests/build/onion-simd.hex", PIPE + ["u_core.fwd_c", "u_core.m_fwd_val"]))
    hz = symbol(elf, "hazards")
    first = min(a for a, s in dis.items() if a >= hz and s.endswith(f"0x{PM4ADDA:x}"))   # the 4-long chain
    # second pass of the hazard section (warm I-cache): last cycle the chain head is in EX
    k = max(i for i, r in enumerate(rows) if stage(r, "EX") == (1, first))
    w = rows[k - 2:k + 6]

    def name(pc):
        s = dis.get(pc, f"{pc:08x}")
        return f"pm4adda.b a3,a1,a2  #{(pc - first) // 4 + 1}" if s.endswith(f"0x{PM4ADDA:x}") else s
    sig = [{"name": "clk", "wave": clock(w, None)}, {}, ["instructions", *pipeline(w, name)], {}]
    acc = [f"{r['u_core.fwd_c']:x}" if stage(r, "EX")[0] and stage(r, "EX")[1] in range(first, first + 16, 4)
           else None for r in w]
    sig.append(["EX", {"name": "fwd_c (accumulator in)", **data(acc)}])
    sig.append(["MEM", {"name": "m_fwd_val (S + C)",
                        **data([f"{r['u_core.m_fwd_val']:x}" if stage(r, "MEM")[0] and stage(r, "MEM")[1]
                                in range(first, first + 16, 4) else None for r in w])}])
    save("v22_simd_accum", sig,
         "PM4ADDA.B back to back: one per cycle, accumulator forwarded from MEM",
         f"from simulation: simd.S hazard section, 2nd pass, cycles {k - 2}–{k + 5}", hscale=2)


def pmp_trap():
    elf = "sw/tests/build/onion-pmp.elf"
    dis = disasm(elf)
    rows = cycles(simulate("sw/tests/build/onion-pmp.hex",
                           PIPE + ["u_core.mem_redirect", "u_core.dc_req"]))
    # first access the PMP denies: m_q.pmp_bad (2nd-to-last field) with m_q valid
    k = next(i for i, r in enumerate(rows) if stage(r, "MEM")[0] and bit_from_top(r, "m_q", 248))
    w = rows[k - 3:k + 4]
    sig = [{"name": "clk", "wave": clock(w, None)}, {},
           ["instructions", *pipeline(w, lambda pc: dis.get(pc, f"{pc:08x}"))], {},
           ["MEM", {"name": "m_q.pmp_bad", "wave": bit([int(stage(r, "MEM")[0] and bit_from_top(r, "m_q", 248))
                                                          for r in w])},
            {"name": "mem_redirect", "wave": bit([r["u_core.mem_redirect"] for r in w])},
            {"name": "dc_req (never raised)", "wave": bit([r["u_core.dc_req"] for r in w])}]]
    save("v22_pmp_trap", sig,
         "PMP-denied store: checked in EX, trapped in MEM, no D-cache request",
         f"from simulation: pmp.S, first denied access, cycles {k - 3}–{k + 3}", hscale=2)


def clic_vec():
    elf = "sw/clictest/build/clictest.elf"
    dis = disasm(elf)
    rows = cycles(simulate("sw/clictest/build/clictest.hex",
                           ["clk", "u_core.pc_f", "u_core.e_q", "u_core.take_trap", "u_core.vf_start",
                            "u_core.vf_arm_q", "u_core.vf_wait_q", "u_core.vf_go_q", "u_core.vf_tgt_q",
                            "u_clic.irq_valid", "u_clic.irq_id", "u_clic.ack_q", "u_clic.ip_q"]))
    # first hardware-vectored trap whose table word hits in the I-cache (one WAIT cycle)
    starts = [i for i, r in enumerate(rows) if r["u_core.vf_start"]]
    k = next(i for i in starts if sum(r["u_core.vf_wait_q"] for r in rows[i:i + 20]) == 1)
    iid = rows[k]["u_clic.irq_id"]
    w = rows[k - 2:k + 6]
    tgt = rows[k + 4]["u_core.vf_tgt_q"]

    def pcl(pc):
        if pc == tgt:
            return "handler"
        return "table entry" if not dis.get(pc) else dis[pc]
    sig = [{"name": "clk", "wave": clock(w, None)}, {},
           ["CLIC", {"name": f"ip[{iid}]", "wave": bit([(r["u_clic.ip_q"] >> iid) & 1 for r in w])},
            {"name": "irq_valid", "wave": bit([r["u_clic.irq_valid"] for r in w])},
            {"name": "ack_q (mask)", "wave": bit([r["u_clic.ack_q"] for r in w])}], {},
           ["core", {"name": "take_trap", "wave": bit([r["u_core.take_trap"] for r in w])},
            {"name": "vf_arm_q", "wave": bit([r["u_core.vf_arm_q"] for r in w])},
            {"name": "vf_wait_q", "wave": bit([r["u_core.vf_wait_q"] for r in w])},
            {"name": "vf_go_q", "wave": bit([r["u_core.vf_go_q"] for r in w])},
            {"name": "pc_f", **data([pcl(r["u_core.pc_f"]) for r in w])}]]
    save("v22_clic_vec", sig,
         f"CLIC hardware vectoring: interrupt {iid} → table word → handler",
         f"from simulation: clictest, first warm vectored trap, cycles {k - 2}–{k + 5}", hscale=3)


def pmu_stop():
    rows = cycles(simulate("sw/pmutest/build/pmutest.hex",
                           ["clk", "aclk", "sclk", "pwm_clk", "u_core.cclk", "u_core.sleep_q", "u_core.irq_wake",
                            "u_pmu.stop_q"]))
    k0 = next(i for i in range(1, len(rows)) if rows[i]["u_pmu.stop_q"] and not rows[i - 1]["u_pmu.stop_q"])
    k1 = next(i for i in range(k0, len(rows)) if not rows[i]["u_pmu.stop_q"])
    a, b = rows[k0 - 3:k0 + 3], rows[k1 - 2:k1 + 4]

    def lvl(key):        # two windows, '|' marks the gap; the level carries across it
        x, y = bit([r[key] for r in a]), bit([r[key] for r in b], str(a[-1][key]))
        return x + "|" + y[1:]

    def clk(key):
        x = clock(a, key)
        y = clock(b, key, "p" if a[-1][key] else "l") if key else "." * len(b)
        return x + "|" + y[1:]
    sig = [{"name": "clk", "wave": clk(None)}, {},
           ["pmu / core", {"name": "sleep_q (core)", "wave": lvl("u_core.sleep_q")},
            {"name": "stop_q", "wave": lvl("u_pmu.stop_q")},
            {"name": "irq_wake", "wave": lvl("u_core.irq_wake")}], {},
           ["clocks", {"name": "cclk (core)", "wave": clk("u_core.cclk")},
            {"name": "sclk (stop domain)", "wave": clk("sclk")},
            {"name": "pwm_clk (CLKEN ∧ ¬stop)", "wave": clk("pwm_clk")},
            {"name": "aclk (always-on)", "wave": clk("aclk")}]]
    save("v22_pmu_stop", sig,
         "Stop mode: enter on WFI with DEEP = 1, leave on an interrupt",
         f"from simulation: pmutest, first stop, cycles {k0 - 3}–{k0 + 2} and {k1 - 2}–{k1 + 3} "
         f"({k1 - k0} cycles stopped)", hscale=2)


FIGS = {"simd_accum": simd_accum, "pmp_trap": pmp_trap, "clic_vec": clic_vec, "pmu_stop": pmu_stop}

if __name__ == "__main__":
    for n in sys.argv[1:] or FIGS:
        FIGS[n]()
