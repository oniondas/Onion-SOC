#!/usr/bin/env python3
"""Make the v2.1-only figure set the report uses.

The diagrams in docs/figures are the repository's history view: blocks carry small
"v2" / "v2.1" tags and some titles and notes compare with older versions. The
report describes v2.1 alone and keeps version differences to the comparison
chapter, so this script copies every figure it uses into build/fig/ and
  * removes the version tags (the tag rectangle, its text and the legend entries),
  * rewrites titles and notes that name an older version.
The drawings themselves (blocks, wires, states) are not touched.
The figures the README shows are also written to docs/figures/v2.1/ (committed), so the
README and the report show the same v2.1 view.
Every rewritten string must match exactly once, so a changed source figure fails
loudly instead of silently keeping an old label.

    python3 docs/report/v2.1/charts.py && python3 docs/report/v2.1/figs.py
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.normpath(os.path.join(HERE, '..', '..', 'figures'))
OUT = os.path.join(HERE, 'build', 'fig')
README_OUT = os.path.join(SRC, 'v2.1')
README_SET = ['soc_top.svg', 'core_pipeline.svg', 'mul_split.svg', 'bpred.svg']

# exact text rewrites: (file, old text, new text)
REWRITE = [
    ('soc_top.svg', 'OnionSoC v2 — top level', 'OnionSoC v2.1 — top level'),
    ('soc_top.svg', 'pipelined MUL, DIV 34 cyc', 'split MUL, late branches'),
    ('core_pipeline.svg', 'core — 5-stage pipeline (v2.1)', 'core — 5-stage pipeline'),
    ('mul_split.svg', 'mul — split multiplier: carry-save in EX, final add in MEM (v2.1)',
     'mul — split multiplier: carry-save in EX, final add in MEM'),
    ('mul_split.svg', 'Why: v2 had partial products → reduction → 64-bit add in EX, right behind the forwarding '
     'mux (67 logic levels, the deepest path of the core).',
     'Why split: partial products → reduction → 64-bit add in one stage would sit behind the forwarding '
     'mux (67 logic levels).'),
    ('clock_gating.svg', 'Clock gating — 86 integrated clock gates in the core (v2)',
     'Clock gating — 86 integrated clock gates in the core'),
    ('dma.svg', 'dma — 2-channel AXI4 DMA (v2.1)', 'dma — 2-channel AXI4 DMA'),
    ('dma.svg', 'else the extension byte (v2.1: no second buffer, 55 047 µm², was 79 788).',
     'else the extension byte (no second buffer).'),
    ('accel.svg', 'CTRL (PACK: two int16 per word, v2.1)', 'CTRL (PACK: two int16 per word)'),
    ('fsm_all.svg', 'All state machines and how they interact (v2.1)', 'All state machines and how they interact'),
    ('fsm_mdu.svg', 'MUL/MULH* no longer use this unit (v2)', 'MUL/MULH* use the split multiplier'),
    ('periph_v2.svg', 'v2 peripherals — I²C master, PWM timer, windowed watchdog',
     'I²C master, PWM timer, windowed watchdog'),
    ('verification_flow.svg', 'demo, UART boot, v2 peripherals,', 'demo, UART boot, peripherals,'),
    ('wave_axil_bridge.svg', 'axil_reg_bridge (v2): a burst moves one beat per cycle',
     'axil_reg_bridge: a burst moves one beat per cycle'),
    ('wave_axil_bridge.svg', 'LEN = 0 has exactly the v1 timing.', 'LEN = 0 is a single-beat transfer.'),
    ('wave_dcache_miss.svg', 'D-cache clean miss (v2): one 4-beat INCR burst, then REREAD; the load completes after '
     '≈ 7 cycles (v1: ≈ 10)', 'D-cache clean miss: one 4-beat INCR burst, then REREAD; the load completes after '
     '≈ 7 cycles'),
    ('wave_pipeline_hazards.svg', 'v2: load-use stall (1 bubble), then a mispredicted branch: the EX redirect is '
     'registered (redir_q), so it costs 3 cycles (v1: 2)', 'Load-use stall (1 bubble), then a mispredicted '
     'branch: the EX redirect is registered (redir_q), so it costs 3 cycles'),
]

TAG_RECT = re.compile(r'<rect x="[^"]+" y="[^"]+" width="(?:21|29)" height="13" rx="3" fill="(?:#d55e00|#3d4f66)"/>\n?')
TAG_TEXT = re.compile(r'<text [^>]*>(?:v2|v2\.1|new in v2|new in v2\.1|new or changed in v2\.1)</text>\n?')
LEFT = re.compile(r'>[^<]*(?:\bv1\b|\bv2\b(?!\.1)|\(v2\.1)[^<]*<')


def clean(name):
    s = open(os.path.join(SRC, name), encoding='utf8').read()
    for f, old, new in REWRITE:
        if f != name:
            continue
        o = old.replace('<', '&lt;')
        if s.count(o) != 1:
            sys.exit(f'{name}: expected one "{old[:50]}", found {s.count(o)}')
        s = s.replace(o, new.replace('<', '&lt;'))
    s = TAG_RECT.sub('', s)
    s = TAG_TEXT.sub('', s)
    left = LEFT.findall(s)
    if left:
        sys.exit(f'{name}: version text left: {left}')
    os.makedirs(OUT, exist_ok=True)
    outs = [OUT] + ([README_OUT] if name in README_SET else [])
    for d in outs:
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name), 'w', encoding='utf8') as f:
            f.write(s)


if __name__ == '__main__':
    used = set()
    for md in sorted(os.listdir(HERE)):
        if md.endswith('.md'):
            used |= set(re.findall(r'build/fig/([\w.]+\.svg)', open(os.path.join(HERE, md)).read()))
    for name in sorted(used | set(README_SET)):
        clean(name)
    # the "what changed" chart from charts.py, for the README
    ch = os.path.join(HERE, 'build', 'changes.svg')
    if os.path.exists(ch):
        os.makedirs(README_OUT, exist_ok=True)
        with open(ch, encoding='utf8') as f, open(os.path.join(README_OUT, 'changes.svg'), 'w', encoding='utf8') as g:
            g.write(f.read())
    print(f'{len(used)} figures -> {OUT}')
