# v2.1: coverage back above v1

## Where v2 stood

| | v1 | v2 | v2.1 |
|---|---|---|---|
| Line + branch | 97.9 % | 90.7 % | **98.1 %** (1213/1237) |
| Toggle, raw | 91.0 % | 81.6 % | **90.1 %** (15 300/16 985) |
| Toggle, with documented exclusions | 99.1 % | 87.2 % | **97.8 %** |

v2 added the I²C, PWM, watchdog, DMA, scratchpad and the whole debug path (JTAG DTM,
debug module, SBA bridge) but most of their tests ran only on the normal simulator, not
the coverage build, so their lines and bits counted as uncovered. The JTAG test was the
largest gap: it drives the SoC through a socket and had never been run with coverage.

## What changed

* **JTAG debug test on the coverage build.** `scripts/debug_test.py` takes `SIM_OBJ`
  and writes `build/syscov/jtag_debug.dat`.
* **New debug checks** (42 → 45 in total): SBA to unmapped addresses (sberror 2), 64-bit
  SBA (sberror 4), single SBA read and write without auto-increment, a walk of all
  writable dpc bits, unknown CSR (cmderr 3), a command ignored while cmderr is set,
  DMCONTROL / HARTINFO / HALTSUM0 reads, an unimplemented DMI address, and
  `dmactive = 0` resetting the module.
* **Toggle firmware** (`sw/cov/toggle.c`): v2 peripheral register sweeps, watchdog
  counter from its maximum values, the PWM prescaler through all 16 bits, the DMA error
  path on both channels, DMA register writes while busy, unused register offsets, and
  the accelerator's ReLU clamp.
* **Profiling-log run** in `run_system_tests.py`: the late-branch test with `+mplog`
  and `+cglog`, checking that mispredict, load-use and clock-gate lines are printed
  (these hooks produced the profiles the v2.1 changes are based on).

## Bugs the new checks found

Both in `rtl/debug/dm.sv`, both spec deviations that OpenOCD does not trip over:

1. **`dmactive = 0` did not reset the module.** The 0.13.2 spec says clearing dmactive
   resets the DM to its initial state; v2 kept DATA0, sberror, sbbusyerror and the SBA
   configuration. Now they are reset.
2. **Wrong error for a 64-bit SBA access.** An unsupported size must report sberror 4.
   The alignment check (which only knows sizes 0 to 2) also failed for it and won, so v2
   reported 3 (alignment). The size check now has priority.

## New toggle exclusions

Each rule is in `scripts/toggle_exclusions.py` with its reasoning; only bits that never
toggled are ever excluded, and each rule names the reason the bits are constant:

* AXI burst length bits 7:4 (no master issues more than 16 beats)
* I²C / PWM read data bits 31:16 (16-bit registers)
* RAS entries, the RAS top and BTB tags: upper PC bits of committed instructions, which
  are only ever in ROM or SRAM
* dcsr fields fixed by the debug spec
* Booth "+1" vector and low carry-save bits of the multiplier that are zero by
  construction (checked with a bit-exact Python model of the tree over all ops, corner
  pairs and 30 000 random pairs)

## What is still not covered, and why

24 line points. Most are FSM `default:` arms and `CG || en` conditions that are
constant in one build (unreachable by design), the `$readmemh` plusarg branches of the
boot ROM, and three DM lines that need a DMI access *while* a system-bus access is in
flight (sbbusyerror), which the JTAG test cannot time: one DMI scan is ~45 TCK and an
SBA access finishes in a few system clocks.

Two lines in `mac_accel.sv` (the ReLU clamp) are exercised and checked by the toggle
firmware, but Verilator never counts them; v1 shows the same two lines uncovered.

Toggle coverage with exclusions is 97.8 %, still below v1's 99.1 %. The design is
about twice v1's size; the remaining untoggled bits are spread over the bus fabric
(crossbar and bridge address/response bits) and are left visible rather than excluded
without a proof.

The full per-file table is in `coverage_report.md` (output of
`scripts/coverage_report.py`).
