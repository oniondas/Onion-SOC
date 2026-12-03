#!/usr/bin/env python3
"""Assemble the v2.2 report chapters from the design notes in docs/v2.2/.

The notes stay the single source of the text. This script copies each one into
build/, gives it a chapter title, turns links to other notes into plain text, and
inserts the figures at fixed anchors. Every anchor must match exactly once, so an
edited note fails loudly instead of losing a figure.

    python3 docs/report/v2.2/chapters.py     -> docs/report/v2.2/build/0*.md
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.normpath(os.path.join(HERE, '..', '..', 'v2.2'))
FIG = os.path.normpath(os.path.join(HERE, '..', '..', 'figures', 'v2.2'))
OUT = os.path.join(HERE, 'build')


def fig(name, caption, cls='big'):
    path = os.path.join(FIG, name) if '/' not in name else os.path.join(OUT, name.split('/')[-1])
    return f'\n<figure><img class="{cls}" src="{path}" alt="{name}"><figcaption>{caption}</figcaption></figure>\n\n'


INTRO = '''v2.2 turns the v2.1 core into a microcontroller an RTOS can use: an unprivileged mode with
memory protection, a priority interrupt controller with hardware vectoring, real low-power
modes, and packed SIMD for the short integer kernels an MCU runs. Each feature follows a
RISC-V standard or a pinned draft, so the toolchains and the official tests already know it.
This chapter gives the measured results; one chapter per feature follows, each with the
reasoning, the maths, the pipeline details and how it was verified.

'''

CHAPTERS = [
    ('01_results.md', 'RESULTS.md', 'Results {#results}', [
        ('## Function\n', INTRO + fig('soc_top.svg', '<b>The v2.2 SoC.</b> New in v2.2 (green tags): the CLIC '
         'and the PMU in the always-on domain, the stop domain on its own clock, per-block clock enables, and the '
         'core changes (U-mode, PMP, SIMD). Drawn from <code>rtl/top/soc_top.sv</code>.'), 'before'),
        ('### How the Fmax got there\n', fig('../build/fmax_history.svg', '<b>Fmax per build</b> on the Artix-7 35T. '
         'M1 and M2 were measured on the tree before the FPGA timing work was merged, so compare each with the bar '
         'above it, not across.', 'chart'), 'after-table'),
    ]),
    ('02_pmp.md', 'pmp_umode.md', 'U-mode and memory protection {#pmp}', [
        ('### Why 8 entries and 4-byte granularity\n', fig('fsm_priv.svg', '<b>Privilege modes.</b> Traps enter M, '
         'MRET returns to the mode saved in MPP. MRET and (with TW = 1) WFI are illegal in U.', 'half'), 'before'),
        ('## Where the checks sit in the pipeline\n', fig('pmp.svg', '<b>Where the PMP checks sit.</b> Fetch is '
         'checked in IF; loads and stores are checked in EX behind the address adder, registered, and trapped in '
         'MEM.'), 'after'),
        ('## Cost\n', fig('wave_pmp_trap.svg', '<b>A denied store, from simulation</b> (<code>pmp.S</code>, '
         'VCD of the Verilator model). The store reaches MEM with <code>pmp_bad</code> set: no D-cache request, '
         'the three younger instructions are flushed and the trap handler is fetched the next cycle.', 'half'),
         'before'),
    ]),
    ('03_clic.md', 'clic.md', 'CLIC: priority interrupts {#clic}', [
        ('## The maths\n', fig('clic.svg', '<b>The CLIC and its side of the core.</b> The arbitration tree is '
         'registered, so it never shares a timing path with the core.'), 'before'),
        ('## Latency\n', fig('fsm_clic_vec.svg', '<b>Hardware vectoring</b> (<code>vf_*</code> in '
         '<code>core.sv</code>): the table word is fetched like an instruction, registered, then used as the '
         'next fetch address.', 'half') + fig('wave_clic_vec.svg', '<b>A vectored interrupt, from simulation</b> '
         '(<code>sw/clictest</code>). The pending bit is set by the store that reached the CLIC; the trap is taken '
         'the cycle the registered winner is valid; the acknowledge clears it and masks the stale winner for one '
         'cycle.', 'half'), 'before'),
    ]),
    ('04_pmu.md', 'pmu.md', 'Sleep, stop and clock control {#pmu}', [
        ('## How it works\n', fig('pmu.svg', '<b>The PMU and the clock gates.</b> Every domain is one gate deep '
         'from the clock root; the stop flop and the counters live in the always-on domain.'), 'after'),
        ('## Not built, stated plainly\n', fig('fsm_pmu.svg', '<b>Power states</b>, from <code>sleep_q</code> in '
         'the core and <code>stop_q</code> in the PMU.', 'half') + fig('wave_pmu_stop.svg', '<b>Entering and '
         'leaving stop, from simulation</b> (<code>sw/pmutest</code>). The core clock stops first, then the stop '
         'domain; the always-on clock never stops. On wake both restart on the second edge.', 'half'), 'before'),
    ]),
    ('05_simd.md', 'simd.md', 'Packed SIMD {#simd}', [
        ('### The third register read\n', fig('simd.svg', '<b>The SIMD datapath.</b> Lane operations finish in EX; '
         'dot products leave EX as carry-save S and C and are finished by the adder MUL already uses in MEM.'),
         'before'),
        ('## Results\n', fig('wave_simd_accum.svg', '<b>Four accumulating dot products back to back, from '
         'simulation</b> (<code>simd.S</code>, second pass). Each one reads the previous result from the MEM '
         'forward: a3 = 5, 2d71, 5add, 8849, b5b5.', 'half'), 'before'),
        ('What the numbers say, without spin:\n', fig('../build/simd_speedup.svg', '<b>Speed-up over plain '
         'RV32IM</b>, cycles from <code>sw/simdbench</code>. The accelerator bars include copying the operands in '
         'with CPU stores.', 'chart'), 'before'),
    ]),
]


def build():
    os.makedirs(OUT, exist_ok=True)
    for out, src, title, inserts in CHAPTERS:
        text = open(os.path.join(DOCS, src)).read()
        lines = text.split('\n', 1)
        assert lines[0].startswith('# '), src
        text = f'# {title}\n' + lines[1]
        text = re.sub(r'\[([^\]]+)\]\((?!https?:)[^)]+\.md\)', r'\1', text)     # links to other notes
        for anchor, html, where in inserts:
            n = text.count(anchor)
            if n != 1:
                sys.exit(f'{src}: anchor {anchor!r} found {n} times')
            i = text.index(anchor)
            if where == 'before':
                text = text[:i] + html + text[i:]
            elif where == 'after':
                j = i + len(anchor)
                text = text[:j] + html + text[j:]
            else:   # after the first table following the anchor
                j = text.index('\n\n', text.index('\n|', i) + 1)
                text = text[:j] + '\n' + html + text[j:]
        with open(os.path.join(OUT, out), 'w') as f:
            f.write(text)
        print('wrote', os.path.join(OUT, out))


if __name__ == '__main__':
    build()
