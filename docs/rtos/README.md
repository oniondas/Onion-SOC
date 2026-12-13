# FreeRTOS on OnionSoC v2.2

OnionSoC runs a preemptive RTOS: the unmodified FreeRTOS kernel (V11.3.3, MIT
licence) on a port written for this chip, with the OnionSoC driver layer made
task-aware. Everything in this folder and in `sw/rtos/` is OnionSoC code. The
kernel itself is third-party and is fetched, not copied, by
`scripts/fetch_third_party.sh` (pinned commit), the same way CoreMark and
riscv-tests are.

| Path | What |
|---|---|
| `sw/rtos/port/portmacro.h`, `port.c`, `portasm.S` | The port: context switch, tick, critical sections, interrupt stack, tickless idle |
| `sw/rtos/FreeRTOSConfig.h` | Kernel configuration (debug and `RTOS_RELEASE` builds) |
| `sw/rtos/rtos_drv.h/.c` | Blocking, thread-safe UART / I2C / SPI / DMA / GPIO calls on top of the async drivers |
| `sw/rtos/rtos_hooks.c` | Assert, stack-overflow and malloc-failed hooks |
| `sw/rtosbench/` | Measurements (context switch, interrupt-to-task, critical sections, tick cost, idle) |
| `sw/rtosdemo/` | Six-task demo: UART shell, I2C sensor + alarm, DMA, button, LED |
| `tb/cocotb_sys/test_rtosbench.py`, `test_rtosdemo.py` | The full SoC in Verilator, with a board model around it |
| `scripts/rtos_size.py` | Code and RAM per component |

Results: [RESULTS.md](RESULTS.md). Run everything with
`python3 tb/cocotb_sys/run.py` (about 15 minutes).

## Why a port is the interesting part

A kernel like FreeRTOS is portable C. The few hundred lines that touch the
hardware decide how fast and how safe it is on a given chip: how a task's
registers are saved, where interrupts run, what "disable interrupts" means,
how the tick is generated, and what the CPU does when nothing is ready. The
stock FreeRTOS RISC-V port assumes a CLINT (one machine-interrupt line, an
`ecall` to yield, `mstatus.MIE` for critical sections). OnionSoC v2.2 has a
CLIC instead, with 8 preemption levels, a hardware threshold register,
hardware vectoring and a stack-swap CSR. The port below is built around those.

## 1. Context switch: one place, lowest level (the PendSV model)

All task switches happen in one interrupt handler, `freertos_yield_isr`: CLIC
ID 31 (a software-only ID), edge-triggered, hardware vectored, at **level 1, the
lowest level**. `portYIELD()` writes 1 to its pending bit. From an interrupt,
`portYIELD_FROM_ISR(x)` does the same.

Because the switch is the lowest level, the hart only takes it when no other
interrupt is active. So it always interrupts a *task*, never a handler, and the
frame it pushes describes that task and nothing else. Three things follow:

* An interrupt that wakes a task does not switch itself. It pends the switch,
  finishes, and the switch runs when the last nested handler returns. Many
  wake-ups inside one burst of interrupts cost one switch.
* The kernel's critical-section nesting count can be a single global. A switch
  can only happen with the threshold at 0 (see 2), which means the nesting count
  is 0, so no task is ever switched out in the middle of one. The stock RISC-V
  port has to save that count per task.
* The switch handler is preemptible by interrupts above the kernel's level
  while it picks the next task (it runs `vTaskSwitchContext` with the threshold
  raised to `configKERNEL_MAX_LEVEL` and MIE on).

This is the scheme Cortex-M ports use with PendSV. The CLIC makes it possible
here because it has levels; a plain CLINT does not.

**Frame.** 128 bytes on the task's own stack: `mepc`, `mcause`, `x1`,
`x5`–`x31`, one pad word (16-byte alignment, as the psABI requires). `gp` and
`tp` are the same for every task and are not saved. `mcause` matters on a CLIC:
its `mpil`, `mpie` and `mpp` fields are what the final `mret` restores, so a new
task's first frame holds `mcause = (3 << 28) | (1 << 27)`: return to M-mode, MIE
on, at interrupt level 0.

**Making `portYIELD()` synchronous.** FreeRTOS expects a task-level yield to
have switched by the time the call returns. Pending the interrupt is a store
over the bus to the CLIC, and the hart takes the interrupt a few cycles later,
so `vPortYield()` spins on the pending bit when the switch can be taken (task
level, threshold 0, MIE on). The bit clears when the switch is taken, and the
task only leaves the loop after it has been switched back in. Inside a
critical section or an interrupt it just leaves the bit pending.

## 2. Critical sections raise a threshold, they don't disable interrupts

`taskENTER_CRITICAL()` writes `mintthresh` instead of clearing `mstatus.MIE`:

    mintthresh = (configKERNEL_MAX_LEVEL << 5) | 0x1F = (4 << 5) | 0x1F = 0x9F

With `mnlbits = 8` a level-L interrupt has the 8-bit level `(L << 5) | 0x1F`,
and the hart takes an interrupt only if its level is above
`max(mintstatus.mil, mintthresh)`. So 0x9F masks levels 1–4 (the kernel-aware
interrupts) and leaves **levels 5–7 untouched**. Those can never be delayed by
the kernel, at the price that they must not call the FreeRTOS API. This is the
CLIC equivalent of `BASEPRI` on a Cortex-M3/M4.

From an ISR, `portSET_INTERRUPT_MASK_FROM_ISR()` raises the threshold with one
`csrrw` (atomic: no interrupt can land between reading the old value and
writing the new one) and the matching clear puts back exactly the value it
found, so nesting needs no counter.

Measured (RESULTS.md, "Critical sections"): inside a 2 000-cycle FreeRTOS
critical section a level-7 interrupt starts in 20 cycles; with `MIE` cleared
instead it waits the full 2 000.

| Level | Used for | May call FreeRTOS? |
|---|---|---|
| 7, 6, 5 | hard real-time handlers (motor control, a sampling clock) | no |
| 4 | free | yes (`...FromISR`) |
| 3 | UART, I2C, SPI, GPIO | yes |
| 2 | machine timer (tick), DMA | yes |
| 1 | context switch | (it is the switch) |
| 0 | tasks | |

## 3. Interrupts run on their own stack (`mscratchcswl`)

Without help, every interrupt pushes its frame on whatever stack it lands on,
so each task stack must be large enough for the task *plus* the deepest
possible interrupt nesting. With six nested levels at ~130 bytes each (80-byte
entry frame plus the handler's own), that is ~800 bytes added to every task:
about 5 KB for the demo's seven tasks, in a 64 KB chip.

The CLIC draft has a CSR for exactly this, `mscratchcswl`: `csrrw sp,
mscratchcswl, sp` swaps `sp` with `mscratch` **only if the trap moved the
hart between level 0 and a non-zero level**. The port's common entry
(`freertos_common_entry`, a copy of the driver layer's entry with two extra
instructions) begins and ends with that swap, and `mscratch` holds the top of a
1 KB interrupt stack:

* interrupt lands on a task (level 0 → L): swap, handlers run on the interrupt stack;
* interrupt preempts an interrupt (L → M): no swap, it keeps nesting on the interrupt stack;
* exception (level unchanged): no swap.

The bench checks it (`sp` inside a common-entry handler lies in the interrupt
stack) and measures the high-water mark of the interrupt stack (RESULTS.md).
Hardware-vectored handlers are entered directly by the hart, without the entry
code, so they run on the interrupted stack; they are meant to be tiny.

## 4. Tick: the machine timer, drift-free

`mtime` counts core clocks (prescaler 0), and one tick is

    P = f_clk / f_tick = 100 000 000 / 1 000 = 100 000 clocks   (71 428 at 71.4 MHz)

The tick handler (level 2, common entry) advances the deadline by exactly `P`
(`next += P; mtimecmp = next`), never "now + P". Interrupt latency therefore
shifts *when* a tick is handled, but not where the next deadline lies, so the
tick never drifts. The bench confirms it at the pins: the LED task's period
measured by the testbench is 1 000 000 clocks within the wake-up jitter, with
no accumulation over the run.

The timer interrupt is a level (`mtime >= mtimecmp`). Writing the new deadline
is what clears it, so the handler does that first. A 64-bit compare written as
two 32-bit halves can briefly hold `{old high, new low}`; the port writes the
high half to all ones first, then low, then high, so the intermediate value can
never be in the past and fire a false tick.

Cost: a task that spins on `mcycle` sees each tick as a gap of ~150 cycles
on average (entry, handler, exit, and the cache lines it evicted), so the tick
costs 150 / 100 000 = 0.15 % of the CPU at 1 kHz.

## 5. Idle: tickless sleep, with PMU stop when it is safe

When no task needs the CPU for at least two ticks, the kernel calls
`vPortSuppressTicksAndSleep(N)`. The port then:

1. clears `MIE` (WFI still wakes on a pending enabled interrupt, so an
   interrupt arriving now is not lost, it just waits until step 5);
2. sets `mtimecmp` to the deadline of the N-th tick: `d_(N-1) = d_0 + (N-1) P`,
   where `d_0` is the tick already armed;
3. sleeps: **stop** (`PMU.CTRL.DEEP`, bus, memories and stop-domain peripherals
   clocked off) if no stop-domain peripheral has work in flight (no DMA
   channel busy, no async I2C or SPI transfer), otherwise plain **sleep** (WFI,
   core clock off). Stop is unsafe with an I2C transfer running: the I2C block
   would freeze and could never raise the interrupt the waiting task needs;
4. on wake-up at time `t`, counts the tick periods that really passed,
   whatever woke it:

        c = 0                           if t < d_0
        c = floor((t - d_0) / P) + 1    otherwise, capped at N

   then `vTaskStepTick(c)` and `mtimecmp = d_0 + c P`;
5. sets `MIE` again, and the interrupt that woke it runs.

All of it is 32-bit arithmetic (one `divu`): `N` is capped so `N P < 2^31`,
i.e. `N <= 21 473` ticks (21 s at 100 MHz). Longer idle times just wake once
every 21 s.

Why it matters: with a 1 kHz tick an idle chip wakes 1 000 times a second just
to count. Tickless, it wakes only when a task is due. In the bench a task that
runs every 10 ms gives 7 wake-ups in 70 ms instead of 70, and the stop domain
is clocked off 99.7 % of the time.

## 6. Drivers made task-aware, without changing them

The driver layer's asynchronous calls (`i2c_transfer_async`, `spi_xfer_async`,
`dma_memcpy_async`, GPIO pin callbacks, UART rings) already report completion
from the interrupt through a callback. `rtos_drv.c` turns each into a blocking
call that sleeps instead of spinning:

    rtos_i2c_transfer():  take bus mutex -> start async -> block on task notification
    I2C interrupt, last byte: callback -> vTaskNotifyGiveIndexedFromISR(caller) -> pend switch
                          -> caller wakes with the status -> give mutex

* **Task notifications, not semaphores**, for "transfer done": there is exactly
  one waiter, known in advance, and a notification is a field in its TCB, so
  the give is a few loads and stores with no queue object. Index 1 of the
  notification array is reserved for the drivers, so applications keep index 0.
* **Mutexes per bus**, so two tasks can share the I2C bus; FreeRTOS mutexes
  have priority inheritance, so a high-priority task waiting for the bus
  lends its priority to the holder.
* **UART**: the reader task registers itself *before* it looks at the RX ring;
  a byte arriving between the look and the wait then leaves a notification
  behind, and the wait returns at once. Writers block on the driver's
  "transmission complete" callback instead of spinning on a full ring.
  `rtos_printf()` formats into a buffer and sends a line in one piece, so two
  tasks' lines never interleave.

Two small additions to the driver layer were needed: a "bytes received"
callback in the UART driver (`uart_on_rx`) and a redirect hook in `console.c`
(`console_redirect`). Bare-metal firmware is unaffected; the driver tests
still pass.

## 7. Configuration choices

| Setting | Value | Why |
|---|---|---|
| `configTICK_RATE_HZ` | 1 000 | 1 ms resolution for `vTaskDelay`; tick cost 0.15 % |
| `configMAX_PRIORITIES` | 8 | enough for the demo, one 32-bit ready bitmap |
| `configUSE_PORT_OPTIMISED_TASK_SELECTION` | 1 | next task = `31 - clz(ready bitmap)`; Zbb has `clz`, so selection is O(1) |
| heap | `heap_4`, 16 KB | first fit with coalescing; the demo peaks at ~7 KB |
| `configMINIMAL_STACK_SIZE` | 160 words | the idle task; interrupts don't use task stacks |
| `configUSE_TICKLESS_IDLE` | 2 | the port's own `vPortSuppressTicksAndSleep` |
| `configKERNEL_MAX_LEVEL` | 4 | levels 5–7 stay zero-latency |
| debug build | asserts, `configCHECK_FOR_STACK_OVERFLOW = 2`, run-time stats from `mtime` | `mcycle` stops while the core sleeps, so it would hide idle time; `mtime` does not |
| release build (`-DRTOS_RELEASE`) | none of the above | fewer instructions on every switch; the cycle saving is 5-30 % and is partly hidden by D-cache conflicts (RESULTS.md, section 2) |

The C library is not used. `sw/rtos/include/string.h` and `stdlib.h` declare
the three functions the kernel needs (`memset`, `memcpy`, `strlen`), which
`sw/common/lib.c` provides.

## 8. What the port does not do (yet)

* **U-mode tasks with PMP.** v2.2 has U-mode and 8 PMP entries, enough for the
  FreeRTOS-MPU model (each task gets its stack plus a few regions). It needs
  `mscratchcsw` on the U↔M transition and a system-call path for every API
  function; it is the natural next step.
* **Interrupts above level 4 cannot use the API**, by design. A handler there
  that needs to wake a task pends a level-3 software interrupt instead.
* **Board run**: everything here is RTL simulation of the full SoC. See
  RESULTS.md for what that does and does not prove.
