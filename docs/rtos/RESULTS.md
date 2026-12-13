# FreeRTOS on OnionSoC v2.2: measured results

All numbers come from RTL simulation of the full SoC (`soc_top`: core, caches,
crossbar, CLIC, every peripheral) in Verilator, running the real firmware
images. The simulator is cycle-exact for this synchronous design, so cycle
counts are what the chip does; times assume the 100 MHz simulation clock (the
Arty build runs at 71.4 MHz: multiply times by 1.4). They are not board
measurements; see "What this does and does not show" at the end.

Reproduce: `python3 tb/cocotb_sys/run.py` (all four tests pass: drivers 63/63,
`rtosbench` debug 14/14, `rtosbench` release 14/14, `rtosdemo` 21/21 bench checks).
Raw values: `tb/cocotb_sys/logs/*_results.txt`.

## 1. Switch and wake-up latency (sw/rtosbench)

Cycles, measured with `mcycle` inside the firmware. "Give → wake" is from the
`csrr mcycle` before the give to the first instruction of the woken task after
its blocking call returns. Averages of 39–99 repetitions with warm caches;
min/max are in the raw files.

| Path | debug build | release build |
|---|---:|---:|
| `taskYIELD()` between two equal-priority tasks (per switch) | 281 | 220 |
| `xTaskNotifyGive` → higher-priority task running | 576 | 540 |
| same, full round trip (give, switch, block, switch back) | 1 377 | 1 244 |
| `xSemaphoreGive` → higher-priority task running | 712 | 515 |
| interrupt pended → first instruction of handler (common entry, level 3) | 70 | 62 |
| interrupt pended → first instruction of handler (hardware vectored, level 3) | 34 | 42 |
| handler's `vTaskNotifyGiveFromISR` → task running (common entry) | 605 | 704 |
| interrupt pended → task running (common entry) | 675 | 767 |
| interrupt pended → task running (hardware vectored) | 630 | 644 |
| tick interrupt, time stolen from a running task (avg / max) | 154 / 222 | 148 / 198 |

At 100 MHz an interrupt reaches a waiting task in 6.4–7.7 µs, and a task
switch costs 2.2 µs.

**The release build is not uniformly faster, and that is the most important
finding here.** Removing the asserts, the stack check and the run-time
statistics removes instructions on every path, yet "handler → task" got
*slower* (605 → 704). The cause is the D-cache, not the code.

## 2. Where the cycles go: the direct-mapped D-cache

A retirement trace of one notify round trip (release build, cycle stamped):

| | |
|---|---:|
| instructions | 563 |
| cycles | 1 298 |
| cycles at the core's CoreMark CPI (1.1) | ~620 |
| D-cache misses in the loop (already warm) | 31 |
| cycles stalled on those misses | 415 (32 %) |
| other stalls (bus I/O to the CLIC, traps, branches) | 232 |

The misses are on data the loop touched a few hundred cycles earlier:
`pxCurrentTCB`, `uxTopReadyPriority`, the ready lists, the critical-nesting
count, the two tasks' stack tops. The D-cache is 4 KB direct-mapped with
16-byte lines, so any two addresses 4 KB apart share one line. The FreeRTOS
heap (16 KB, holding every TCB and task stack) covers each cache line four
times, and the kernel's globals sit 4 KB away from some task's stack. A
direct-mapped cache cannot hold both; each switch evicts the other.

The proof is that the numbers move when nothing but the memory layout changes.
Same firmware, only the helper tasks' stack size changed (release build,
cycles):

| helper stack (words) | yield | notify → wake | semaphore → wake | IRQ → task (common) | IRQ → task (vectored) |
|---:|---:|---:|---:|---:|---:|
| 160 | 150 | 438 | 549 | 603 | 531 |
| 200 | 150 | 452 | 586 | 615 | 576 |
| 256 | 211 | 556 | 541 | 740 | 683 |
| 300 | 215 | 487 | 584 | 699 | 612 |
| 384 | 151 | 532 | 592 | 690 | 613 |

A 40 % swing from layout alone. (The sweep ran on an earlier build of the
bench; its 256-word row differs from section 1 for the same reason: other code
changed, and the layout moved.) On this hardware an RTOS's latency is a
property of where the linker and the heap put things, which is exactly what a
real-time system must not depend on. Two hardware changes would fix it, and
both belong on the v3 list:

1. **A 2-way set-associative D-cache** (same 4 KB). Two lines per set is enough
   for "kernel globals + current task stack" to coexist; the trace says that
   recovers up to ~400 cycles per round trip.
2. **Cache-block operations (Zicbom: clean/invalidate by line).** Today the
   only maintenance instruction is FENCE.I, which writes back and drops *both*
   whole caches. The demo's DMA task does that every 10 ms (before each
   transfer), so every task that runs after it starts cold. That is why the
   button latency at the pins in the demo (below, 1 450–1 900 cycles) is more
   than twice the warm-cache figure in the bench (~650): partly the wake-up
   from tickless sleep, mostly a flushed cache (inferred from the warm/cold
   difference, not separately measured).

Software can only pick a lucky layout; it cannot fix this.

## 3. Critical sections: threshold vs MIE

A task holds a critical section for 2 000 cycles and pends one interrupt at
level 3 (kernel-aware) and one at level 7 (above `configKERNEL_MAX_LEVEL`).
Latency from the pend:

| critical section | level 7 | level 3 |
|---|---:|---:|
| `taskENTER_CRITICAL()` (raises `mintthresh` to level 4) | **20** | 2 048 |
| `mstatus.MIE` cleared (the stock RISC-V way) | 2 017 | 2 058 |

Levels 5–7 keep their 20-cycle latency however long the kernel holds a
critical section. With the stock approach nothing above the kernel exists.

## 4. Tick and idle

Tick cost: 148–154 cycles average per tick, 0.15 % of the CPU at 1 kHz
(`P = 100 000` clocks per tick).

Idle behaviour: one task wakes every 10 ticks (10 ms) and toggles a pin, for
70 ms. The testbench times the pin from outside the chip.

| idle mode | wake-ups in 70 ms | core asleep | stop domain off | pin period (clocks) |
|---|---:|---:|---:|---|
| tickless, PMU stop | 7 | 99.7 % | 99.7 % | 999 994 – 1 000 000 |
| tickless, sleep only | 7 | 99.7 % | 0 | 999 995 – 1 000 001 |
| tick every 1 ms, WFI in idle | 70 | 99.5 % | 0 | 999 990 – 1 000 000 |

(release build; debug is within 0.1 %.) Tickless idle cuts wake-ups 10x
here, and by `f_tick × T` in general: an idle second costs 1 000 wake-ups
ticking and one tickless. The asleep fraction barely changes because each
tick wake-up is short (~400 cycles of 100 000); what changes is that the
stop domain (bus, SRAM, caches, I2C/SPI/PWM/DMA) can be clocked off between
deadlines, which only works if the chip does not wake every millisecond.
The period column is the point of the drift-free tick: after six periods
(and 60 ticks counted partly by `vTaskStepTick`) the pin is still on the
1 000 000-clock grid within 10 clocks.

No power figure is given: the RTL simulation has no power model. The PMU
counters say how long each domain was gated, and nothing more.

## 5. Interrupt stack

The common entry moves interrupts that land on a task to a 1 KB interrupt
stack (`mscratchcswl`). The bench checks that a common-entry handler's `sp`
lies inside it, and that a hardware-vectored handler's does not (it runs on
the task stack, as documented). High-water mark of the interrupt stack over
the whole bench: 100 bytes (release), 132 (debug). Without the swap every task
stack would need room for the deepest nesting on top of its own needs.

## 6. Code and RAM (`scripts/rtos_size.py sw/rtosdemo`)

The demo image (six tasks, four drivers in interrupt mode, shell):

| component | code, release | code, debug | static RAM |
|---|---:|---:|---:|
| FreeRTOS kernel (tasks, queue, list, heap_4) | 9 692 | 12 076 | 348 |
| OnionSoC port (port.c, portasm.S, hooks) | 980 | 1 344 | 22 |
| RTOS driver wrappers (rtos_drv.c) | 1 784 | 1 784 | 296 |
| driver layer (sw/drivers) | 4 593 | 4 605 | 1 145 |
| C support + start-up | 832 | 832 | 0 |
| demo application | 2 500 | 2 552 | 1 548 |
| string literals | 2 151 | 2 427 | |
| **total** | **22 532** | **25 620** | **3 359** |
| interrupt stack | | | 1 024 |
| heap (TCBs, stacks, queue, mutexes) | | | 16 384 |

The heap's high-water mark in the demo is 7 088 bytes (16 384 − 9 296 at
minimum free), so 8 KB would do. The whole demo fits in about 33 KB of the
64 KB SRAM. The port itself is under 1 KB of code.

## 7. The demo at the pins (sw/rtosdemo)

| check | result |
|---|---|
| shell: `help`, `ps`, `stats`, `sensor`, `dma`, `mem`, `led`, unknown command | all answered over the UART |
| sensor task reads the temperature over I2C every 20 ms | 2500 read back, 0 errors |
| alarm LED on above 3 500, off below 3 400 (hysteresis) | on 14 ms after the change; stays on at 3 450; off at 3 300 |
| `led 5`: LED period | mean 500 232 clocks (5.002 ms) over 6 periods |
| LED single-period jitter | up to 12 129 clocks (121 µs) |
| button (GPIO 4 edge → GPIO 9 edge, through IRQ, notification, task) | 1 452 – 1 892 clocks (14.5 – 18.9 µs) |
| DMA task: 1 KB copies to the scratchpad, verified | 20 of 20 in 200 ms |
| CPU asleep over the run (PMU counters) | 95.4 %, stop domain off 95.3 % |

The LED jitter is the scheduler doing its job: blink is the lowest-priority
task, and on every other period the DMA task (every 10 ms, about 12 000
cycles of work including a full cache flush) is due on the same tick and runs
first. `vTaskDelayUntil` keeps the deadlines on the tick grid, so the
jitter does not accumulate.

## What this does and does not show

* **Shows:** the port, the kernel and the drivers run correctly on the real
  RTL, with real interrupts from real peripheral RTL, checked from outside the
  chip by an independent testbench (UART bytes, I2C bus, pin timing). Cycle
  counts are exact for this design at any clock frequency, because the whole
  SoC is synchronous to one clock and the simulation is cycle-accurate.
* **Does not show:** board behaviour that the simulation does not model:
  real I2C devices and their timing, UART at 115 200 baud (the simulation
  runs it at 20 Mbaud to save time), power. The v2.2 bitstream that ran
  CoreMark, `clictest` and `pmutest` on the Arty A7 is the same RTL, so a
  board run is expected to match, but it has not been done for this firmware.
