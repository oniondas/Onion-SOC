# v2.2 core on three PDKs: Sky130, IHP SG13G2, ASAP7

The v2.2 core (`rtl/core/`, top module `core`: pipeline, decoder, ALU, MDU, CSRs with CLIC and
PMP, packed SIMD, branch predictor, register file; no caches, memories or peripherals) taken from
RTL to GDSII on three process kits, runs of 2026-12-03/04. Same netlist for all three
(`core/src/core_rtl.v`, from `make -C syn/openlane`); only the integrated clock gate is swapped
for the library's own cell.

| | Sky130 HD | IHP SG13G2 | ASAP7 (predictive) |
|---|---|---|---|
| Process | 130 nm, open, manufacturable | 130 nm BiCMOS, open, manufacturable | 7 nm FinFET research kit, **no fab** |
| Flow | LibreLane 3.0.17 | LibreLane 3.0.17 | OpenROAD flow scripts (`openroad/orfs` image), `CORNER=WC` |
| Target clock | 10 ns | 10 ns | 1500 ps |
| **Fmax reg-to-reg, typical** | **77.2 MHz** (tt, 25 °C, 1.80 V) | **76.1 MHz** (typ, 25 °C, 1.20 V) | **608 MHz** (TT, 0.70 V) |
| **Fmax reg-to-reg, slow** | **40.6 MHz** (ss, 100 °C, 1.60 V) | **47.5 MHz** (slow, 125 °C, 1.08 V) | **404 MHz** (SS, 100 °C, 0.63 V) |
| Fmax reg-to-reg, fast | 120.5 MHz (ff, −40 °C, 1.95 V) | 115.5 MHz (fast, −40 °C, 1.32 V) | not run |
| Fmax incl. core-port paths, typical | 69.3 MHz (debug-register ports) | 70.5 MHz (debug-register ports) | 527 MHz (`clic_ack` port) |
| Std-cell area (all non-fill cells) | 0.724 mm² | 1.220 mm² | 6 108 µm² |
| of which antenna diodes | 0.186 mm² (74 418) | 0.382 mm² (70 260) | none needed |
| Die (30 % / 30 % / 40 % utilisation target) | 1 215 × 1 225 µm = 1.489 mm² | 1 519 × 1 538 µm = 2.336 mm² | 120 × 120 µm = 0.0143 mm² |
| Cells (excl. fill, tap, diodes) | 43 322 | 59 564 | 46 736 |
| Flops / clock gates | 5 082 / 86 | 5 082 / 86 | 5 082 / 86 |
| Timing-repair buffers | 3 575 | 10 084 | 6 909 |
| Power, vectorless, typical, at the target clock | 235 mW at 100 MHz | 184 mW at 100 MHz | 8.5 mW at 667 MHz |
| DRC | Magic 0, KLayout 0 | Magic 0, KLayout 0 | router DRC 0; **no sign-off DRC** |
| LVS | clean (Netgen) | clean (Netgen) | **not run** (no LVS deck); post-route netlist equivalent to synthesis (LEC) |
| Antenna | 0 violating nets | 0 violating nets | 0 violating nets |
| Hold | clean, all 9 corners | clean, all 3 corners | clean (TT, SS) |

Fmax = 1 / (target period − register-to-register setup WNS) at that corner, from post-route
STA with extracted parasitics. It is one implementation per node, not a sign-off frequency: the
tool was asked for 10 ns / 1.5 ns and could not repair every path, so these are the speeds of the
layout that came out, not of the best layout the node could give.

## How far to trust each column

* **Sky130**: same flow, SDC, utilisation and target as the v2.1 layout (89.9 MHz tt, 47.2 MHz ss,
  0.502 mm²), so the comparison is like for like: **v2.2 is 14 % slower and 44 % larger**.
  Combinational area grew 63 % (0.203 → 0.331 mm²): PMP, CLIC CSRs, the SIMD datapath, and a third
  register-file read port. The ss corner (1.60 V, 100 °C) is very pessimistic for Sky130 HD; every
  OnionSoC layout so far fails it at 10 ns.
* **IHP SG13G2**: same RTL, same SDC (ns / pF) and the same LibreLane settings as Sky130. The
  typical-corner speed is the same as Sky130 (76 vs 77 MHz) but the layout is 1.7× the cell
  area: flops are 2.3× the Sky130 area, LibreLane put 2.8× as many timing-repair buffers in, and
  the heuristic antenna diodes take twice the area. The slow-corner numbers (47.5 vs 40.6 MHz) are
  not like for like: the two kits define "slow" differently (IHP 1.08 V, 125 °C; Sky130 1.60 V,
  100 °C). Like Sky130 this layout passes DRC and LVS.
* **ASAP7**: a predictive kit for research; nothing can be made with it. Two things make its
  numbers less solid than the other two columns:
  1. ORFS's ASAP7 default is the *fast* corner (`CORNER=BC`, 0.77 V). This run implemented the
     design at the slow corner (`CORNER=WC`, SS, 0.63 V) and then re-timed the routed design at SS
     and TT with OpenSTA (`asap7/sta_SS.txt`, `asap7/sta_TT.txt`). At the default fast corner the
     same flow would have reported a much higher number.
  2. There is no sign-off DRC or LVS: the KLayout ASAP7 deck in ORFS ran out of memory on 15 GB and
     32 GB machines and was skipped. What is checked: detailed-router DRC 0, antenna 0, and a
     formal equivalence check of the final netlist against the synthesised one (`lec_final.txt`).
  The ASAP7 power is not comparable with the other two columns: different tool (OpenROAD
  `report_power` vs LibreLane's STA power), default switching activity in both, and a 6.7×
  higher clock.

## Critical paths

All three nodes are limited by the same cone: **the EX stage when its operand is forwarded from
MEM**. Reported worst register-to-register paths:

* Sky130 (tt and ss): from `m_q.mul_hi` / `m_q.is_mul` (EX/MEM register bits 71–72) to
  `m_q.result[10..31]`. The multiply result is finished in MEM (sum + carry add) and forwarded into
  EX, then through the EX datapath into the EX/MEM result register: two adders and the forwarding
  mux in one cycle, about 125 cells deep at ss.
* IHP (slow): from an ID/EX control bit (`e_q[238]`, the decoded-control field) to
  `m_q.result[24..30]`: the EX operand selection and datapath.
* ASAP7 (SS and TT): from `m_q.result[8]` to `m_q.result[31]`, through a full-adder chain:
  a value forwarded from MEM into the EX adder / SIMD compressor tree.

The Vivado v2.2 critical paths (fpga/vivado/v2.2/timing in the project files) named five cones:
minstret, the CLIC arbitration tree, the PMP data compare, fetch-PMP to flush, and EX forwarding.
On the ASIC layouts **EX forwarding is the one that limits**. The CLIC shows up as a port path:
`clic_ack` (a trap decision driven straight to a core output) is the worst port-to-port path on
ASAP7 and sixth-worst at tt on Sky130; its 30 % output budget is a guess, since in the SoC it ends at
a CLIC flop. minstret and the PMP compares are not among the worst paths listed in these reports.

The worst paths that include core ports are the debug-register interface (`dbg_reg_addr` →
`dbg_reg_rdata`) on Sky130 and IHP: with the generic 30 % I/O delays of a core-only run, those
paths have no flop on either side of the core. As for v2.1, they are reported, not used for Fmax.

## Files

* `sky130/`, `ihp/`: LibreLane `metrics.json`, the multi-corner STA `summary.rpt`, and the config used.
* `asap7/`: ORFS final metrics (`metrics_6_report.json`), routing metrics (`metrics_5_2_route.json`),
  post-route STA at SS and TT, and the equivalence-check result.
* Flow inputs: `syn/openlane/core/` (Sky130), `syn/openlane/ihp/` (IHP: `config.json`,
  `icg_ihp.v`), `syn/openlane/asap7/` (ORFS `config.mk`, `constraint.sdc` in ps, `icg_asap7.v`).
  IHP and ASAP7 read `core/src/core_rtl_icg.v`: `make -C syn/openlane core/src/core_rtl_icg.v`.
* Cloud jobs: `syn/openlane/vultr/` (`job_ol.sh.tmpl` with `PDK` / `SCL`, `job_orfs.sh.tmpl`).
* Layout images: `docs/figures/layout/core_v22_*` (`render_layout.py <gds> <out> sky130|ihp|asap7`).
* GDS files are not committed (20–70 MB each).
