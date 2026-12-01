# v2 block B5: RISC-V debug + JTAG

**What it is:** OnionSoC can now be debugged with stock tools. You connect OpenOCD 0.12 and GDB
over JTAG, then halt, step, set breakpoints, read and write registers and memory, and reset.
The design follows the RISC-V External Debug Support spec 0.13.2. It has three parts:

| Part | File | Clock |
|---|---|---|
| TAP + Debug Transport Module (DTM) | `rtl/debug/jtag_dtm.sv` | TCK, plus a clk-side handshake |
| Debug Module (DM) | `rtl/debug/dm.sv` | clk |
| Core run control and a register port | `rtl/core/core.sv` | clk |

**Golden model and driver:** `model/jtag_model.py` does both jobs:

* `TapModel` is the TAP state machine.
* `Jtag` produces the pin sequences.
* `Debugger` performs DMI and debug operations.

The cocotb unit test and the system test drive the RTL with this same code.

## Why this subset

A debugger needs four things:

1. Run control: halt, resume, step, and breakpoints.
2. Register access.
3. Memory access.
4. A reset.

The spec allows two ways to provide 2 and 3:

* **Program buffer.** The core executes small instruction sequences fed by the debugger. This
  requires a "debug mode" fetch path and a debug ROM.
* **Abstract Access Register + System Bus Access (SBA).** Registers are read through a port
  into the halted core. Memory is reached through a separate AXI master in the DM.

OnionSoC uses the second way, with `progbufsize = 0`:

* The core needs no new fetch path. A halt is just a pipeline freeze. Registers are reached
  through a mux on the regfile read and write ports and on the CSR port.
* OpenOCD supports this configuration as-is: `riscv set_mem_access sysbus`.

What the second way gives up:

* GDB cannot execute `fence`/`fence.i` on the target. OpenOCD warns about this.
* The core therefore keeps memory consistent itself. It flushes and invalidates the D-cache on
  halt, and invalidates the I-cache on resume. This is why a software breakpoint written over
  SBA is fetched correctly.
* There are no hardware triggers, so breakpoints are software `ebreak`s. They need writable
  memory (SRAM), so you cannot put a breakpoint in boot ROM.

## TAP and DTM

![debug and JTAG block diagram](../figures/debug.svg)

![JTAG TAP state machine](../figures/fsm_jtag_tap.svg)

**TAP:**

* The standard 16-state 1149.1 controller.
* IR is 5 bits. Capture loads `00001`.
* IDCODE `0x10510D1B`: version 1, part 0x0510, manufacturer field 0x68D.
* The IR resets to IDCODE.

| IR | Register | Length |
|---|---|---|
| 0x01 | IDCODE | 32 |
| 0x10 | DTMCS: version 1, abits 7, idle hint 2, dmistat, dmireset/dmihardreset | 32 |
| 0x11 | DMI `{addr[6:0], data[31:0], op[1:0]}` | 41 |
| others | BYPASS | 1 |

TDO changes on the falling edge of TCK, as 1149.1 requires. The debugger samples it on the
rising edge.

**Clock-domain crossing.** TCK has no relation to the SoC clock, so the DTM uses a toggle
handshake:

* **Request.** On Update-DR the TCK side loads addr, data and op, then flips `req_tgl`. The clk
  side double-flops `req_tgl` and starts one DM access when it changes. By that time the
  request fields have been stable for at least 2 clk cycles.
* **Response.** The clk side stores rdata and status, then flips `ack_tgl`. The TCK side
  double-flops it.
* **Busy flag.** `busy = req_tgl != ack_tgl_synced`.

Only one bit crosses in each direction. Each multi-bit bundle is sampled only while the toggle
protocol guarantees it is stable. This avoids the classic bug of a multi-bit bus synchronised
bit by bit.

**Busy.** Suppose Capture-DR (or a new Update-DR) arrives while an access is still in flight:

* The scan returns status 3.
* The condition stays sticky until DTMCS.dmireset.
* The debugger then raises its Run-Test/Idle count. Both OpenOCD and `Debugger._dmi` do this.

## Debug Module

| Register | Implemented |
|---|---|
| `data0` (0x04) | the single data register of the abstract command |
| `dmcontrol` (0x10) | dmactive, haltreq, resumereq, ndmreset, ackhavereset |
| `dmstatus` (0x11) | version 2 (0.13), authenticated, all/any halted, running, resumeack, havereset |
| `hartinfo`, `haltsum0` | present |
| `abstractcs` (0x16) | datacount 1, progbufsize 0, busy, cmderr (W1C) |
| `command` (0x17) | Access Register only: aarsize 2, transfer, write. No postexec or postincrement |
| `sbcs`/`sbaddress0`/`sbdata0` | 8/16/32-bit accesses, autoincrement, readonaddr, readondata, sberror, sbbusyerror |

**cmderr codes:**

| cmderr | Meaning |
|---|---|
| 2 | Unsupported command, size or flag |
| 3 | Exception: unknown register or CSR |
| 4 | Hart not halted |

**Resets:**

* The DM and the DTM run on power-on reset only.
* `ndmreset` resets the rest of the SoC, so a debugger can reset the target and stay connected.
* After any SoC reset, `havereset` reads 1 until it is acknowledged.

## Core changes (`core.sv`)

**Entering debug.** An instruction in EX is replaced by a debug entry when any of these hold:

* `haltreq` is set (cause 3);
* a step has completed (cause 4);
* it is an `ebreak` and `dcsr.ebreakm` is set (cause 1).

On entry, `dpc` is set to that instruction's pc. Debug entry has priority over traps.
Interrupts are masked while stepping.

**Halted state:**

* ID is held, which freezes the pipeline.
* The D-cache flushes and invalidates.
* `dbg_halted` is reported only after the flush ends and WB is empty.

**Register port:** a mux on regfile read port 1 and on the write port; on the CSR module inputs
for CSRs; and on local `dcsr`/`dpc`.

**Resume.** A redirect to `dpc` that also invalidates the I-cache. When `dcsr.step` is set, the
next instruction that reaches EX re-enters debug with cause 4.

**WFI.** A pending `haltreq` keeps the clock gate open and wakes the core from WFI sleep.

**Watchdog.** The WDT `halt` input is `dbg_halted`, so the watchdog does not bite while you sit
at a breakpoint.

## Limitation: SBA is not coherent with the running core

The D-cache is write-back and SBA goes straight to the bus. While the hart runs:

* An SBA read of cacheable memory can return stale data.
* An SBA write to a line the core holds dirty is lost when the line is evicted.

Uncached peripheral registers are always exact; the test watches GPIO_OUT count while the core
runs. For SRAM, halt first; halting writes back and invalidates the cache. OpenOCD halts before
it touches memory, so GDB is unaffected.

The system test first got this wrong: it read `mirror` while running and saw 0. That was the
cache, not a bug.

## Verification

### `tb/cocotb/test_jtag_dtm.py` (6 tests, DTM alone)

The DM behind the DTM is a stub: a 128-entry register file with configurable latency.

| Test | What it checks |
|---|---|
| `tap_walk` | 3000 random TMS steps; the RTL state matches `TapModel` after every edge. 5×TMS=1 always reaches TLR |
| `ids` | IDCODE, IR capture pattern, 1-bit BYPASS, DTMCS fields, TLR reloading IDCODE |
| `dmi_random` | 300 random DMI reads and writes against a dict, with no busy |
| `dmi_busy` | DM latency 60 clk with 0 idle cycles. Status 3 appears (8 retries); data is never corrupted; dmistat stays 3 until dmireset |
| `dmi_fail` | A failed DM op reports status 2, and the next op is fine |
| `trst` | Asynchronous TAP reset in the middle of a scan |

### `scripts/debug_test.py` (full SoC under Verilator, target `sw/dbgtest`)

Setup:

* The simulator runs an OpenOCD `remote_bitbang` server (`+jtag_rbb=<port>`), advancing one
  pin change per clock.
* The Python `Debugger` connects to it over TCP.

32 checks, all passing:

* TAP and DTM: IDCODE, BYPASS, DTMCS.
* Halt with cause 3.
* GPRs: s2/s3 constants, writing s4, and the program copying it to memory.
* x0 stays 0.
* SBA: word, half and byte writes with lane merge; byte and half read lanes; 4-word
  auto-increment; misaligned access giving sberror 3, then clearing it; GPIO_OUT counting while
  running.
* Single step: 60 steps through an ALU loop. Every step is compared with the ISS (`model/iss.py`)
  on pc and five registers. 0 mismatches; cause 4.
* CSRs: misa and mscratch.
* Software breakpoint: `ebreak` planted over SBA plus `ebreakm` gives cause 1 with dpc at the
  breakpoint.
* Resume at a new dpc (`marker`).
* cmderr 4 and 2, then clearing them.
* Halt while asleep in WFI.
* ndmreset: havereset, ackhavereset, and the program restarts (its `.bss` is cleared again).

### With `--gdb` (stock tools)

OpenOCD 0.12 (`scripts/openocd/onion_sim.cfg`) and gdb-multiarch (`scripts/openocd/demo.gdb`)
run against the same simulator:

* OpenOCD finds the TAP with `0x10510d1b`.
* It examines the hart: `datacount=1 progbufsize=0`, `misa=0x40001100`.
* GDB reads registers, runs `stepi`, `break marker` + `continue` stops in `marker`, writes
  memory, and reads `$misa`.

`scripts/run_system_tests.py` runs all of this as the "jtag debug" row.

### Bug found by the system test

SBA checked alignment against the *previous* `sbaddress`. A read-on-address access starts on
the same edge that writes the address. A byte read after a word sequence was therefore flagged
misaligned, and every later read returned stale `sbdata`. The fix checks the incoming address
(`sb_chk_lo`).

## Honest limits

* **No hardware triggers.** You cannot break in ROM or set watchpoints. GDB's `watch` falls back
  to single-stepping, which is very slow.
* **No program buffer.** OpenOCD cannot run `fence.i`. The core's own flush on halt and
  invalidate on resume covers this, but it costs a D-cache flush on every halt.
* **Single hart, no authentication.** Anyone with JTAG access has full control, as on most MCUs
  without a debug lock.
* **Not tested on hardware.** The whole chain runs in simulation only (Verilator + real
  OpenOCD/GDB). On an FPGA, TCK would come from a pin through a BUFG; it is not run.
