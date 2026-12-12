// pmu.c — power management driver (see pmu.h)
#include "pmu.h"

void pmu_stop(void) {
    uint32_t c = PMU_CTRL;
    PMU_CTRL = c | PMU_CTRL_DEEP;
    wfi();
    PMU_CTRL = c;                        // back to plain sleep for the next WFI
}

void pmu_sleep_on_exit(int on) {
    uint32_t c = PMU_CTRL;
    PMU_CTRL = on ? (c | PMU_CTRL_SLEEPONEXIT) : (c & ~PMU_CTRL_SLEEPONEXIT);
}

void pmu_stats_reset(void) { PMU_SLEEPCYC = 0; PMU_STOPCYC = 0; PMU_WAKES = 0; }

void pmu_stats(pmu_stats_t *s) {
    s->sleep_cycles = PMU_SLEEPCYC;
    s->stop_cycles = PMU_STOPCYC;
    s->wakes = PMU_WAKES;
}
