// port.c — FreeRTOS port for OnionSoC v2.2: start-up, tick, critical sections,
// yield and tickless idle. See portmacro.h for the model, docs/rtos/README.md
// for the reasoning and the measurements.
#include "FreeRTOS.h"
#include "task.h"
#include "drivers.h"

// ---------------------------------------------------------------- frame layout
// One context frame, built by portasm.S on the task's own stack:
//   word 0      mepc       where the task resumes
//   word 1      mcause     CLIC fields mpp/mpie/mpil for the MRET
//   words 2..30 x1, x5..x31 (ra, t0-t2, s0-s1, a0-a7, s2-s11, t3-t6)
//   word 31     padding    keeps the frame 128 bytes = a multiple of 16
// gp (x3) and tp (x4) are the same for every task and are not saved.
#define FRAME_WORDS   32
#define F_MEPC        0
#define F_MCAUSE      1
#define F_X(n)        ((n) == 1 ? 2 : (n) - 2)       // x1 -> 2, x5 -> 3, ..., x31 -> 29
// mcause for a task's first MRET: mpp = M (bits 29:28), mpie = 1 (bit 27, so MIE
// comes on), mpil = 0 (bits 23:16: the task runs at base level), minhv = 0.
#define TASK_MCAUSE   ((3u << 28) | (1u << 27))

extern void freertos_common_entry(void);     // portasm.S
extern void freertos_yield_isr(void);        // portasm.S (hardware vectored)
extern void xPortStartFirstTask(void);       // portasm.S

volatile UBaseType_t uxPortCriticalNesting = 0;

// Interrupt stack, used by the common entry whenever it interrupts a task (the
// CLIC swaps sp with mscratch on a level 0 -> non-zero transition).
#ifndef configISR_STACK_BYTES
#define configISR_STACK_BYTES 1024
#endif
__attribute__((aligned(16))) static uint8_t isr_stack[configISR_STACK_BYTES];
uint8_t *const port_isr_stack_top = isr_stack + configISR_STACK_BYTES;
const uint32_t port_isr_stack_bytes = configISR_STACK_BYTES;
uint8_t *const port_isr_stack_base = isr_stack;

static void prvTaskExitError(void) {
    // A task function returned: FreeRTOS tasks must loop forever or delete
    // themselves. Stop loudly instead of running into whatever ra held.
    configASSERT(0);
    for (;;) { }
}

StackType_t *pxPortInitialiseStack(StackType_t *top, TaskFunction_t code, void *params) {
    // top points at the last word of the stack; align down to 16 bytes, then make
    // room for one frame. The first switch to this task pops this frame exactly as
    // if the task had been interrupted at its first instruction.
    StackType_t *sp = (StackType_t *)((uint32_t)(top + 1) & ~15u) - FRAME_WORDS;
    for (int i = 0; i < FRAME_WORDS; i++) sp[i] = 0;
    sp[F_MEPC]     = (StackType_t)code;
    sp[F_MCAUSE]   = TASK_MCAUSE;
    sp[F_X(1)]     = (StackType_t)prvTaskExitError;  // ra
    sp[F_X(10)]    = (StackType_t)params;            // a0 = argument
    return sp;
}

// ---------------------------------------------------------------- tick
// mtime counts core clocks (prescale 0), so one tick is exactly
//   period = configCPU_CLOCK_HZ / configTICK_RATE_HZ  clocks (100 000 at 100 MHz, 1 kHz).
// The next deadline is kept in RAM and advanced by exactly one period each tick,
// so the tick rate is as exact as the crystal: no drift from interrupt latency.
#define TICK_PERIOD   (configCPU_CLOCK_HZ / configTICK_RATE_HZ)
static uint64_t next_tick;                 // mtime of the next tick interrupt

static inline void set_cmp(uint64_t t) {
    TIMER_CMP_HI = 0xFFFFFFFFu;            // no false match while the halves change
    TIMER_CMP_LO = (uint32_t)t;
    TIMER_CMP_HI = (uint32_t)(t >> 32);
}

static void port_tick_isr(void) {
    // Runs at portTICK_LEVEL through the common entry. The timer interrupt is a
    // level (mtime >= mtimecmp), so re-arming first is what clears it.
    next_tick += TICK_PERIOD;
    set_cmp(next_tick);
    uint32_t m = ulPortRaiseThreshold();
    if (xTaskIncrementTick() != pdFALSE) portCLIC_IP(portYIELD_ID) = 1;
    vPortSetThreshold(m);
}

// ---------------------------------------------------------------- scheduler start
BaseType_t xPortStartScheduler(void) {
    // Interrupts are masked to KERNEL_MAX by the kernel at this point (it called
    // portDISABLE_INTERRUPTS). The CLIC is already set up by irq_init(); the
    // drivers have attached their handlers through it.
    TIMER_PRE = 0;                                  // mtime = core clocks
    csr_write(0x340, (uint32_t)port_isr_stack_top); // mscratch = interrupt stack
    // Our common entry replaces the driver layer's: same mnxti loop, plus the
    // interrupt-stack swap. Handlers attached with irq_attach() still work.
    csr_write(mtvec, (uint32_t)freertos_common_entry | 3u);
    irq_attach_vectored(portYIELD_ID, freertos_yield_isr, portYIELD_LEVEL, IRQ_EDGE);
    next_tick = timer_now() + TICK_PERIOD;
    set_cmp(next_tick);
    irq_attach(CLIC_ID_MTI, port_tick_isr, portTICK_LEVEL, IRQ_LEVEL);
    uxPortCriticalNesting = 0;
    xPortStartFirstTask();                          // never returns
    return pdFALSE;
}

void vPortEndScheduler(void) { configASSERT(0); }

// ---------------------------------------------------------------- critical sections
// A task's critical section raises mintthresh to KERNEL_MAX. Nesting is a single
// global count: a context switch only happens in the level-1 interrupt, which a
// critical section masks, so no task can be switched out with the count above 0.
void vPortEnterCritical(void) {
    ulPortRaiseThreshold();
    uxPortCriticalNesting++;
}

void vPortExitCritical(void) {
    configASSERT(uxPortCriticalNesting);
    if (--uxPortCriticalNesting == 0) vPortSetThreshold(0);
}

// ---------------------------------------------------------------- yield
// Pending the switch interrupt is a bus store to the CLIC; the hart takes the
// interrupt a few cycles later (store + registered arbitration). FreeRTOS
// expects portYIELD() to have switched by the time it returns, so a task that
// can take the interrupt waits for the pending bit to clear: it clears when the
// switch is taken, and this task only gets past the loop once it is switched
// back in. Inside a critical section or an interrupt the switch cannot be taken
// yet; there it stays pending and runs when the threshold drops back to 0 or the
// last interrupt returns, which is exactly what the kernel wants.
void vPortYield(void) {
    portCLIC_IP(portYIELD_ID) = 1;
    if (uxPortCriticalNesting == 0 && !xPortIsInsideInterrupt() && (csr_read(mstatus) & MSTATUS_MIE)) {
        while (portCLIC_IP(portYIELD_ID) & 1) { }
    }
}

// ---------------------------------------------------------------- tickless idle
// Called by the idle task (scheduler suspended) when no task needs to run for
// xExpectedIdleTime ticks. Program the timer for the last of those ticks, sleep,
// then work out how many tick periods really passed, whatever woke us.
//
//   deadline d_i = next_tick + i * period, i >= 0 (d_0 is the tick already armed)
//   sleep until d_{N-1}; on wake, at time t:
//     completed ticks c = 0 if t < d_0, else floor((t - d_0) / period) + 1
//   then vTaskStepTick(c) and next_tick = d_c.
// Everything is in 32-bit: N is capped so that N * period < 2^31.
//
// Sleep or stop: WFI alone stops the core clock (sleep). With PMU.CTRL.DEEP the
// bus, memories and the stop-domain peripherals stop too (stop), but those
// peripherals cannot wake the chip, so stop is only safe when none of them has
// work in flight. port_stop_ok() asks the drivers.
#define MAX_IDLE_TICKS  ((0x7FFFFFFFu / TICK_PERIOD) - 1u)
volatile uint8_t port_tickless_enabled = 1;  // 0: idle just does WFI every tick
volatile uint8_t port_stop_enabled = 1;      // 0: never use PMU stop
volatile uint32_t port_idle_sleeps, port_idle_stops;

static int port_stop_ok(void) {
    if (!port_stop_enabled) return 0;
    if (dma_busy(0) || dma_busy(1)) return 0;
    if (i2c_async_busy() || spi_async_busy()) return 0;
    return 1;
}

void vPortSuppressTicksAndSleep(TickType_t want) {
    if (!port_tickless_enabled) return;              // the idle hook will WFI instead
    irq_global_disable();                            // MIE off; WFI still wakes on pending
    if (eTaskConfirmSleepModeStatus() == eAbortSleep) { irq_global_enable(); return; }
    uint32_t n = want > MAX_IDLE_TICKS ? MAX_IDLE_TICKS : want;
    uint64_t d0 = next_tick;
    set_cmp(d0 + (uint64_t)(n - 1u) * TICK_PERIOD);
    if (port_stop_ok()) { port_idle_stops++; pmu_stop(); }
    else                { port_idle_sleeps++; wfi(); }
    uint64_t t = timer_now();
    uint32_t c = 0;
    if (t >= d0) c = (uint32_t)(t - d0) / TICK_PERIOD + 1u;
    if (c > n) c = n;                                // the tick ISR counts any overshoot
    next_tick = d0 + (uint64_t)c * TICK_PERIOD;
    set_cmp(next_tick);                              // clears the timer level if it fired
    if (c) vTaskStepTick(c);
    irq_global_enable();                             // whatever woke us runs now
}

// Idle hook: with tickless idle switched off, sleep until the next interrupt (at
// worst the next tick). With it on, the kernel calls vPortSuppressTicksAndSleep
// before this whenever at least configEXPECTED_IDLE_TIME_BEFORE_SLEEP ticks are free.
void vApplicationIdleHook(void) {
    if (!port_tickless_enabled) { port_idle_sleeps++; wfi(); }
}
