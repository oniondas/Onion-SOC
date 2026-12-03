# v2.2: PMU, sleep and stop modes with wake-up

## Why

v2 gave the hart a real WFI: the core stops its own clock until an enabled
interrupt is pending. That's the "sleep" every MCU has. It isn't the state an MCU
spends most of its life in, though. While the core sleeps, the crossbar, the 64 KB
SRAM, the caches and every peripheral are still clocked, and on a chip this size
that is most of the clock tree. Real MCUs add a deeper state that also stops
the bus and the peripherals that can't wake the chip (Cortex-M SLEEPDEEP, STM32
"Stop"). They also add a register that turns off the clock of unused blocks
(the STM32 RCC enables). v2.2 adds both, plus Cortex-M's *sleep-on-exit*, which
lets an interrupt-driven program skip its idle loop altogether.

## What was built

| Mode | Entered by | Clock off | Wakes on | Wake-up |
|---|---|---|---|---|
| Sleep | `WFI` | core (v2) | any enabled interrupt (`mie` / CLIC enable; `mstatus.MIE` not needed), debug halt | 6 cycles* |
| Stop | `WFI` with `PMU.CTRL.DEEP = 1` | core, I/D-cache, crossbar, bus bridges, ROM, SRAM, scratchpad, accelerator, SPI, I2C, PWM, DMA | interrupts from the always-on blocks: timer, CLIC (software-pended), interrupt controller, GPIO, UART. Also the watchdog (by reset), debug halt, and a debugger bus access | 4–5 cycles* |
| Sleep-on-exit | `PMU.CTRL.SLEEPONEXIT = 1` | as sleep (or stop with DEEP) | as above | as above |

\* From the cycle `mtime` reaches `mtimecmp` to the core reading `mtime` again
(one bus read included), measured by `sw/pmutest`. Stop is not slower than sleep
in these runs. The gate opens on the same edge that sees the wake-up, and the
remaining difference is bus timing.

Plus per-block clock enables (`PMU.CLKEN`): UART, GPIO, SPI, accelerator, I2C,
PWM, DMA. The timer, CLIC, interrupt controller, watchdog and PMU can't be turned
off, so nothing that can wake the chip or reset it can be disabled by mistake.

Registers at `0x2000_A000`:

| Offset | Name | |
|---|---|---|
| 0x00 | CTRL | [0] DEEP, [1] SLEEPONEXIT |
| 0x04 | CLKEN | [0] UART [1] GPIO [2] SPI [3] ACC [4] I2C [5] PWM [6] DMA, reset all 1 |
| 0x08 | STATUS | [0] LASTSTOP: the last sleep reached stop; [1] HELDOFF: the DMA delayed it |
| 0x0C | SLEEPCYC | cycles the core spent asleep (sleep or stop); writable |
| 0x10 | STOPCYC | cycles the stop domain's clock was off; writable |
| 0x14 | WAKES | wake-ups; writable |

`SLEEPCYC / elapsed` is the idle fraction, read by the firmware itself. The
same signal is a top-level output (`awake_o`, with `stop_o`) so the FPGA board
can show it on an LED.

## How it works

**Two clock domains, one clock.** The *always-on* domain gets `aclk`, which is `clk`
through a gate that is always enabled. The *stop* domain gets `sclk`, which is
`clk` through one gate whose enable is `!stop_q`. The always-on gate exists only so
that every domain has the same depth from `clk` (one BUFGCE each on the FPGA): with
the always-on logic on the raw clock, every always-on ↔ stop path would see one
buffer's insertion delay as skew. On the ASIC `aclk` is `clk`, and CTS balances it.
On the FPGA all the BUFGCEs are fed from the PLL output (`clk_root`), not from
`clk`'s own BUFG: a BUFG can feed only one cascaded BUFG, and Vivado refuses to
place nine (Place 30-120). From the PLL every domain is exactly one global buffer
deep.
Same source and same edges, so there is no clock-domain crossing, nothing to
synchronise, and STA treats both as one clock. On the ASIC the gate is the same
Sky130 ICG cell the v2 core gate uses. On the FPGA it is a **BUFGCE**, a second
global buffer fed by the same clock. That matters. A fabric clock enable stops
the flops toggling, but the clock tree keeps toggling, and the tree is a large
share of an idle FPGA design's dynamic power. In simulation both are modelled as
latch + AND (`clk_gate_root` in `rtl/core/clk_gate.sv`), so the FPGA-style
Verilator model really stops too.

**The per-block enables** are also gates hanging directly off the clock root (one
BUFGCE each on the FPGA, 9 global buffers in all with `aclk` and `sclk`, out of
32). They are never cascaded behind the stop gate. Cascaded BUFGs would add a
buffer delay of skew between the domains, and Vivado would have to close timing
across it. A stop-domain block's enable
is `CLKEN[i] & !stop`.

**Entering and leaving stop** is one flop in `pmu.sv`:

    enter:  DEEP & core asleep & !wake & !debug & !DMA busy
    leave:  wake | debug

`wake` is the core's `irq_wake`: an enabled interrupt is pending. It is
combinational from the CSR flops, which hold their values while stopped, and from
the interrupt lines, which come from the always-on domain. So it stays correct
while the core's own clock is off. `debug` is a halt request, or the debugger's
system-bus master asking for the bus. The bus wakes for the access and stops
again afterwards (`scripts/debug_test.py` checks this: STOPCYC keeps rising
between two debugger reads of it).

**Why it is safe to freeze the bus at any edge.** Everything that takes part in a
bus transaction is in the stop domain and stops on the same edge: the masters
(caches, DMA), the crossbar, the bridges and the memories. A burst stopped
half-way resumes exactly where it was. Only one kind of signal crosses into the
always-on domain: a bridge's register strobe (`reg_req`, combinational from its
handshake) going to the timer, UART, CLIC and the rest. If the domain froze with
a strobe high, an always-on block would see it on every cycle of the stop. A
UART read would pop a byte per cycle. `soc_top` ANDs every strobe with
`!stop`. The strobe is then seen exactly once, on the first edge after wake-up,
which is also the bridge's next edge. Read data is registered in the block and
only changes on a strobe, so it is still valid when the bridge resumes.

**The DMA rule.** When stop is requested while a DMA transfer is running, it is
held off: the core sleeps and the bus keeps running until the DMA is idle, then
stop starts (STATUS.HELDOFF records it). The other choice, freezing the DMA
mid-transfer, is what some MCUs do. But it makes "start a transfer, stop until its
done-interrupt" hang forever, because a frozen DMA never raises that interrupt.
For the same reason the DMA's own clock gate stays open while it is busy, whatever
CLKEN says. A bus master frozen in the middle of an AXI handshake would break the
protocol.

**A gated block** keeps all its state. Its register reads return 0 (the bridge's
read data is masked), and writes are lost. Its outputs hold: a PWM pin stays at
its level.

**Sleep-on-exit.** An MRET that returns to the base level sets `sleep_q` in the
same cycle it redirects fetch to `mepc`. "Base level" means any MRET in CLINT mode,
and in CLIC mode one that restores `mil = 0`. The redirect is already registered,
so on wake-up fetch continues at `mepc`, and the interrupt that woke the hart is
taken on the first instruction there. That is the same `mepc` as if the code had
run and executed a WFI. The architectural state is identical to "MRET, then WFI".
That is why the ISS needs no change and RTL/ISS traces still match.

**Reset in stop.** Every gate's enable includes `rst`, so a reset (watchdog, debug
`ndmreset`, pin) reaches the stopped domain. The watchdog is always-on, so it
still protects a chip that stopped and never woke. `sw/pmutest` does exactly that
and checks the reboot.

## Not built, stated plainly

* **No power gating, no voltage scaling, no PLL stop.** Stop only stops clocks.
  Leakage in the v2.1 Sky130 report is under 1 µW, so on this process the clock is
  where the power goes. That is the reason this is enough, not an oversight.
* **mtime runs on the main clock.** A real MCU keeps its timer on a 32 kHz
  oscillator in stop. The Arty has no 32 kHz source.
* **Peripherals in the stop domain can't wake the chip** (SPI, I2C, PWM, the
  accelerator, DMA completion). That is the definition of the stop domain.
  Firmware waiting for one of them uses sleep, not stop.

## Verification

| What | How | Result |
|---|---|---|
| System test | `sw/pmutest`: sleep (PWM keeps counting, mcycle stops, SLEEPCYC); stop (PWM frozen: +14 counts over 3000 cycles, STOPCYC 2959); stop requested during a 640-cycle DMA (held off, then entered, data intact); CLKEN (gated PWM frozen, reads 0, ignores writes, resumes from where it stopped; DMA gate held open until done); sleep-on-exit (3 interrupts, code after WFI runs once, after the third); watchdog reset from stop | 19 checks, both models |
| Debug | `scripts/debug_test.py`: debugger bus reads while stopped (the bus wakes, stop resumes), halt request wakes a stopped hart with `dpc` in the WFI loop | pass |
| Unit test | `tb/cocotb/test_pmu.py`: 3600 random cycles of sleep / wake / debug / DMA-busy / DEEP vs a model of the stop flop, STATUS and the counters | pass |
| Regression | everything else, on the ASIC-style and FPGA-style models | `scripts/regress_all.sh` |
| Power | Arty: awake LED and XADC (if the board has the current sense), ASIC: OpenSTA power from a busy-vs-stop VCD | pending (M5) |
