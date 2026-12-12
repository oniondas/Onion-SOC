// pmu.h — power management: sleep, stop, sleep-on-exit, clock gating
//
// Hardware (rtl/periph/pmu.sv, docs/v2.2/pmu.md):
//   sleep : WFI. The core's clock stops until an ENABLED interrupt is pending
//           (enabled at the CLIC; mstatus.MIE does not matter). Everything else
//           keeps running. Wake-up about 6 cycles.
//   stop  : WFI with PMU.CTRL.DEEP = 1. The bus, memories, caches and the
//           "stop-domain" peripherals (SPI, I2C, PWM, DMA, accelerator) stop too.
//           Only the always-on blocks can wake it: timer, GPIO, UART, CLIC
//           software interrupts (and the watchdog, by reset). If a DMA transfer
//           is running, stop waits for it (STATUS.HELDOFF).
//   sleep-on-exit: an MRET back to base level goes straight to sleep, so an
//           interrupt-only program needs no idle loop at all.
//   CLKEN : per-block clock enables. A gated block keeps its state, reads 0 and
//           ignores writes.
//
// The race every sleep loop must avoid:
//     while (!done) wfi();            // WRONG
//   If the interrupt that sets `done` arrives between the test and the WFI, the
//   core sleeps with nothing left to wake it. The fix uses the fact that WFI
//   wakes on a pending interrupt even with MIE = 0:
//     MIE off; while (!done) { wfi(); MIE on; MIE off; }; MIE on
//   With MIE off the interrupt cannot run between the test and the WFI; it stays
//   pending, so WFI returns at once, and the brief "MIE on" lets the handler run.
//   PMU_WAIT_UNTIL(cond) below is exactly that.
#ifndef DRV_PMU_H
#define DRV_PMU_H
#include <stdint.h>
#include "drv_common.h"
#include "csr.h"

static inline void pmu_sleep(void) { wfi(); }
void pmu_stop(void);
void pmu_sleep_on_exit(int on);
static inline void pmu_clock_disable(uint32_t blocks) { PMU_CLKEN &= ~blocks; }
static inline void pmu_clock_enable(uint32_t blocks)  { PMU_CLKEN |= blocks; }

typedef struct { uint32_t sleep_cycles, stop_cycles, wakes; } pmu_stats_t;
void pmu_stats_reset(void);
void pmu_stats(pmu_stats_t *s);

#define PMU_WAIT_UNTIL(cond)                          \
    do {                                              \
        uint32_t s_ = irq_save();                     \
        while (!(cond)) {                             \
            wfi();                                    \
            irq_restore(s_);                          \
            s_ = irq_save();                          \
        }                                             \
        irq_restore(s_);                              \
    } while (0)

#endif
