#!/usr/bin/env python3
"""Activity-weighted clock-pin energy of the core (v2 clock gating).

usage: scripts/cg_power.py <core_mapped.v> <sim log with +cglog lines>

Method (no gate-level simulation needed for the clock tree leaves):
  * From the Sky130 netlist, count the flops on every clock net and map each
    ICG's GCLK net to its RTL instance.
  * From the RTL simulation (+cglog), take for every ICG the number of gated
    clock pulses n_gclk and parent clock pulses n_clk.
  * Clock-pin energy per core cycle
        E = sum_icg ( n_gclk*F_icg*E_ff + n_clk*E_icg ) / N  +  F_free*E_ff
    with E_ff = 46.1 fJ (dfxtp_1 CLK internal 40.3 + C*V^2 5.8) and
    E_icg = 39.5 fJ (dlclkp_1 CLK internal 26.1 + C*V^2 13.4), Sky130 HD tt
    1.80 V 25 C Liberty values. Leaves only: no CTS buffers, no data-side
    toggling. It is a lower-bound model, identical for both designs compared.
"""
import re, sys, collections

E_FF, E_ICG = 46.1, 39.5  # fJ per clock cycle at the cell's CLK pin

net = open(sys.argv[1]).read()
alias = {}
for a, b in re.findall(r"assign\s+(\S+(?:\s\S+)?)\s*=\s*(\S+)\s*;", net):
    alias[a.strip()] = b.strip()
def root(n):
    seen = 0
    while n in alias and seen < 50:
        n, seen = alias[n], seen + 1
    return n
ffs = collections.Counter(root(m.strip()) for m in re.findall(r"\.CLK\(([^)]*)\)", net))
icg_out = {}
for inst, g in re.findall(r"dlclkp_1\s+(\S+)\s*\(.*?\.GCLK\(([^)]*)\)", net, re.S):
    icg_out[root(g.strip())] = re.sub(r"\.u_icg$", "", inst.lstrip("\\"))
# the ICG cells themselves have a CLK pin too: drop them from flop counts
icg_clk = collections.Counter(root(c.strip()) for c in re.findall(r"dlclkp_1\s+\S+\s*\(\s*\.CLK\(([^)]*)\)", net))
for k, v in icg_clk.items():
    ffs[k] -= v

act = {}
for inst, g, c in re.findall(r"\[cg\] TOP\.soc_top\.u_core\.(\S+) (\d+) (\d+)", open(sys.argv[2]).read()):
    act[inst] = (int(g), int(c))
N = act["u_cg_core"][1]

def gkey(inst):
    return "core clock (WFI gate)" if inst == "u_cg_core" else re.sub(r"\[\d+\]", "[*]", inst)

groups = collections.defaultdict(lambda: [0, 0.0, 0.0])  # flops, ff energy, icg energy
total_ff = 0
for n, cnt in ffs.items():
    if cnt <= 0:
        continue
    total_ff += cnt
    if n in icg_out:
        inst = icg_out[n]
        g, c = act[inst]
        key = gkey(inst)
        groups[key][0] += cnt
        groups[key][1] += g * cnt * E_FF / N
    else:
        groups["free-running clk (" + n + ")"][0] += cnt
        groups["free-running clk (" + n + ")"][1] += cnt * E_FF
for inst, (g, c) in act.items():
    key = gkey(inst)
    groups[key][2] += c * E_ICG / N

print(f"core cycles N = {N}, flops = {total_ff}, ICGs = {len(act)}")
print(f"{'group':40s} {'flops':>6s} {'ff fJ/cyc':>10s} {'icg fJ/cyc':>10s} {'duty':>7s}")
tot = 0.0
for k, (f, e, i) in sorted(groups.items(), key=lambda x: -x[1][1] - x[1][2]):
    duty = e / (f * E_FF) if f else 0
    print(f"{k:40s} {f:6d} {e:10.0f} {i:10.0f} {100*duty:6.1f}%")
    tot += e + i
ungated = total_ff * E_FF
print(f"gated clock-pin energy   : {tot:8.0f} fJ/cycle = {tot/1000:.1f} uW/MHz")
print(f"same flops, no gating    : {ungated:8.0f} fJ/cycle = {ungated/1000:.1f} uW/MHz")
print(f"v1 (4413 flops, no gating): {4413*E_FF:8.0f} fJ/cycle = {4413*E_FF/1000:.1f} uW/MHz")
print(f"reduction vs ungated     : {100*(1-tot/ungated):.1f}%")
