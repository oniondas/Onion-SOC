// portmacro.h — FreeRTOS port for the OnionSoC v2.2 hart (RV32IM + Zicsr, CLIC)
//
// This file and port.c / portasm.S are the OnionSoC port: the only part of an
// RTOS that knows about the hardware. The kernel (tasks.c, queue.c, list.c, ...)
// is the unmodified FreeRTOS-Kernel, fetched by scripts/fetch_third_party.sh.
// docs/rtos/README.md explains every decision made here; the short version:
//
//   * Context switches happen in ONE place: a software interrupt at the lowest
//     CLIC level (level 1, ID 31, hardware vectored). portYIELD() just pends it.
//     It can only run when no other interrupt is active, so it always saves and
//     restores a task, never an interrupt frame. That is the Cortex-M PendSV
//     model, and it is why the port needs no per-task critical-nesting count.
//
//   * Critical sections do not touch mstatus.MIE. They raise the CLIC threshold
//     (mintthresh) to the kernel's top level, KERNEL_MAX_LEVEL. Interrupts above
//     it (levels 5..7) are never delayed by the kernel; they must not call the
//     FreeRTOS API. This is the CLIC equivalent of the Cortex-M BASEPRI register.
//
//   * Kernel-aware interrupts (levels 1..4) go through the port's common entry,
//     which moves to a dedicated interrupt stack when it interrupts a task
//     (CLIC mscratchcswl: one instruction, swaps only on a level 0 <-> non-zero
//     transition). Task stacks therefore never have to hold interrupt nesting.
//
//   * The tick is the machine timer (CLIC ID 7) with mtime counting core clocks,
//     re-armed as deadline += period so it never drifts. Tickless idle (WFI, or
//     PMU stop when no stop-domain peripheral is busy) is built in.
#ifndef PORTMACRO_H
#define PORTMACRO_H
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef uint32_t StackType_t;
typedef long BaseType_t;
typedef unsigned long UBaseType_t;
typedef uint32_t TickType_t;
#define portSTACK_TYPE   uint32_t
#define portBASE_TYPE    long
#define portMAX_DELAY    ((TickType_t)0xFFFFFFFFUL)
#define portTICK_TYPE_IS_ATOMIC 1   /* a 32-bit load is atomic on RV32 */

#define portSTACK_GROWTH      (-1)
#define portTICK_PERIOD_MS    ((TickType_t)1000 / configTICK_RATE_HZ)
#define portBYTE_ALIGNMENT    16    /* RISC-V psABI: sp is 16-byte aligned */
#define portNOP()             __asm__ volatile("nop")
#define portMEMORY_BARRIER()  __asm__ volatile("" ::: "memory")

// ---------------------------------------------------------------- CLIC levels
// Level L (0..7) is clicintctl = L << 5; with mnlbits = 8 the 8-bit level the
// hart compares is (L << 5) | 0x1F. Writing that value to mintthresh masks
// every interrupt at level <= L.
#define portLEVEL_TO_THRESH(L)  ((((uint32_t)(L)) << 5) | 0x1Fu)
#define portYIELD_LEVEL       1u    /* context switch (lowest: runs last) */
#define portTICK_LEVEL        2u    /* machine timer */
#ifndef configKERNEL_MAX_LEVEL
#define configKERNEL_MAX_LEVEL 4u   /* highest level allowed to call FromISR APIs */
#endif
#define portYIELD_ID          31u   /* software-only CLIC ID used for the switch */
#define portCSR_MINTTHRESH    0x347
#define portCSR_MINTSTATUS    0xFB1

// ---------------------------------------------------------------- critical sections
extern volatile UBaseType_t uxPortCriticalNesting;
void vPortEnterCritical(void);
void vPortExitCritical(void);

// Raise the threshold, return the old one. csrrw is one atomic instruction, so an
// interrupt between "read old" and "write new" is impossible. The threshold only
// ever goes up here: an ISR at level 3 that enters a critical section raises it
// to KERNEL_MAX and then puts back exactly what it found.
static inline uint32_t ulPortRaiseThreshold(void) {
    uint32_t old;
    __asm__ volatile("csrrw %0, 0x347, %1" : "=r"(old) : "r"(portLEVEL_TO_THRESH(configKERNEL_MAX_LEVEL)) : "memory");
    // If the caller already had a higher threshold (it was at a level > KERNEL_MAX
    // by mistake, or nested deeper), keep the higher one.
    if (old > portLEVEL_TO_THRESH(configKERNEL_MAX_LEVEL))
        __asm__ volatile("csrw 0x347, %0" :: "r"(old) : "memory");
    return old;
}
static inline void vPortSetThreshold(uint32_t t) {
    __asm__ volatile("csrw 0x347, %0" :: "r"(t) : "memory");
}

#define portSET_INTERRUPT_MASK_FROM_ISR()       ulPortRaiseThreshold()
#define portCLEAR_INTERRUPT_MASK_FROM_ISR(x)    vPortSetThreshold(x)
#define portDISABLE_INTERRUPTS()                ((void)ulPortRaiseThreshold())
#define portENABLE_INTERRUPTS()                 vPortSetThreshold(0)
#define portENTER_CRITICAL()                    vPortEnterCritical()
#define portEXIT_CRITICAL()                     vPortExitCritical()

// ---------------------------------------------------------------- yield
// Pend the level-1 switch interrupt (an edge-triggered CLIC ID, so writing its
// pending byte is all it takes). See port.c for why task-level yields wait.
void vPortYield(void);
#define portCLIC_IP(id)  (*(volatile uint8_t *)(0x20021000u + 4u * (id)))
#define portYIELD()                     vPortYield()
#define portYIELD_WITHIN_API()          vPortYield()
#define portEND_SWITCHING_ISR(x)        do { if (x) portCLIC_IP(portYIELD_ID) = 1; } while (0)
#define portYIELD_FROM_ISR(x)           portEND_SWITCHING_ISR(x)

// True when called from an interrupt (any level above 0 is active).
static inline BaseType_t xPortIsInsideInterrupt(void) {
    uint32_t s;
    __asm__ volatile("csrr %0, 0xFB1" : "=r"(s));
    return (s >> 24) != 0;          // mintstatus.mil is bits 31:24
}

// ---------------------------------------------------------------- task selection
// configUSE_PORT_OPTIMISED_TASK_SELECTION: one bit per priority in a word, and
// the highest ready priority is 31 - clz(word). Zbb gives clz as one instruction,
// so picking the next task costs the same for 2 priorities or 32.
#if configUSE_PORT_OPTIMISED_TASK_SELECTION == 1
#define portRECORD_READY_PRIORITY(p, r)    (r) |= (1UL << (p))
#define portRESET_READY_PRIORITY(p, r)     (r) &= ~(1UL << (p))
#define portGET_HIGHEST_PRIORITY(top, r)   top = (31UL - (uint32_t)__builtin_clz(r))
#endif

// ---------------------------------------------------------------- tickless idle
void vPortSuppressTicksAndSleep(TickType_t xExpectedIdleTime);
#define portSUPPRESS_TICKS_AND_SLEEP(x)    vPortSuppressTicksAndSleep(x)

#define portTASK_FUNCTION_PROTO(f, p)  void f(void *p)
#define portTASK_FUNCTION(f, p)        void f(void *p)

// Run-time statistics clock: mtime (core clocks, keeps counting through sleep;
// mcycle stops while the core clock is gated, so it would hide idle time).
#define portCONFIGURE_TIMER_FOR_RUN_TIME_STATS()  do { } while (0)
#define portGET_RUN_TIME_COUNTER_VALUE()          (*(volatile uint32_t *)0x20002010u)

#ifdef __cplusplus
}
#endif
#endif
