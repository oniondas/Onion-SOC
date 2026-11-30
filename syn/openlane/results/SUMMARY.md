# OnionSoC core: Sky130 RTL-to-GDSII results

LibreLane 3.0.17 (OpenLane 2), sky130A / sky130_fd_sc_hd, run on a Vultr 16-vCPU server on 2026-11-30.
Top module `core`, 4,413 flops, FP_CORE_UTIL 40, die 941 x 952 µm (0.896 mm²).

"v1 SDC" is the original constraints (30 % I/O delay on every port). "v2 SDC" is `core_v2.sdc`: 0.5 / 0.8 ns output delay on
ic_addr_next / dc_addr_next, with false paths on the unconnected address bits.

## Timing at nom_tt_025C_1v80 (post-route, with extracted parasitics)

| Run | Period | Setup WNS | Setup TNS | reg-to-reg WNS | Hold WNS | ss setup WNS | ff setup WNS |
|---|---|---|---|---|---|---|---|
| v1 SDC | 10 ns | -4.472 | -997.8 | -2.536 | +0.319 | -14.21 | -0.284 |
| v1 SDC | 12.5 ns | -2.548 | -77.8 | -0.470 | +0.297 | -12.21 | +1.512 |
| v1 SDC | 15 ns | -0.888 | -20.7 | +2.161 | +0.319 | -10.59 | +2.822 |
| v2 SDC | 10 ns | -1.853 | -618.1 | -1.511 | +0.318 | -11.80 | +2.212 |
| **v2 SDC** | **12.5 ns** | **+0.712** | **0** | **+1.022** | **+0.276** | -9.27 | +3.183 |

**Headline: v2 SDC at 12.5 ns closes timing at the typical corner. Fmax(tt) = 1 / (12.5 - 0.712) ≈ 84.8 MHz.**
The 10 ns v2 run gives the same answer (1 / 11.853 ≈ 84.4 MHz). At the slow corner (ss, 100 °C, 1.60 V), Fmax ≈ 1 / (12.5 + 9.27) ≈ 46 MHz.

All runs fail setup at the ss corners, as expected for Sky130 HD at 1.60 V. Because of that, LibreLane ends each run with
"deferred errors" (its timing checker), but only after GDS, DRC, LVS and antenna have finished. v2 12.5 ns has a small hold violation at ss (-0.28 ns, 25 paths), and tt and ff are hold-clean.

## Critical path (all runs)
The worst tt paths all start at flop `_51190_` (renumbered `_51186_` in one run) and end at `ic_addr_next[*]`, passing through 36–38 logic levels.
The chain is forwarding, then branch compare and redirect, then the next-PC mux, then the I-cache RAM address. The top three in v2 12.5 ns are:
- `_51190_` → ic_addr_next[9]: 36 levels, arrival 11.04 ns, slack +0.712
- `_51190_` → ic_addr_next[7]: 37 levels, arrival 11.04 ns, slack +0.714
- `_51190_` → ic_addr_next[5]: 38 levels, arrival 11.00 ns, slack +0.748

The worst reg-to-reg path is about 11.5 ns (tt).

## Physical (v2 SDC, 12.5 ns)
- Std-cell area 0.536 mm², including 5,326 timing-repair buffers. Utilisation with fill is 62 %.
- 23,638 logic cells, 4,413 flops, 39,479 antenna diodes (heuristic diode insertion), 12,348 tap cells.
- Wirelength 1.90 m. Power 175 mW (tt, default activity).
- **DRC (Magic + KLayout): 0. LVS (Netgen): clean. Antenna: 0 violating nets.** XOR (Magic vs KLayout GDS): 0.
- Max slew warnings: 12,913 across all corners (154 at tt), mostly at ss.

## Files
- `core_v2sdc_p12.5.gds.gz` (20 MB, not committed; in the project files): final GDS of the best run
- `layout_core_full.png`: whole die (met1 to met4). `layout_core_zoom.png`: a 25 µm crop at die centre showing the standard cells.
- `v1sdc_p*/`, `v2sdc_p*/`: metrics.json, STA summary.rpt (all 9 corners), nom_tt max paths, manufacturability.rpt (DRC/LVS/antenna), the config and SDC used.
