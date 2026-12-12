// timer.h — machine timer (mtime / mtimecmp): time base, delays, alarms
//
// The hardware (rtl/periph/timer.sv) is a CLINT-style 64-bit counter, mtime,
// that adds 1 every PRESCALE+1 clocks, and a 64-bit compare, mtimecmp. The
// machine timer interrupt (CLIC ID 7) is the LEVEL (mtime >= mtimecmp): it stays
// asserted until software moves mtimecmp past mtime. That is why the alarm ISR
// always writes mtimecmp, either the next deadline or "never" (all ones).
//
// Tick rate maths
//   f_tick   = f_clk / (PRESCALE + 1)
//   PRESCALE = round(f_clk / f_tick) - 1
//   With f_clk = 100 MHz: f_tick = 1 MHz -> PRESCALE 99, 1 tick = 1 us exactly.
//   At 71.43 MHz a 1 MHz request gives PRESCALE 70 -> 1.006 MHz (+0.6 %), so
//   timer_tick_hz() returns the rate actually achieved and the delay helpers
//   use it, never the requested value.
//   PRESCALE 0 (f_tick = f_clk) makes mtime equal to elapsed cycles, which is
//   what the latency benchmarks use.
//
// Wrap-round: a 64-bit counter at 100 MHz wraps after 5 800 years, so the
// driver uses 64-bit deadlines and never has to think about it. The 32-bit
// helpers compare with (int32_t)(now - deadline) >= 0, which is correct across
// a wrap as long as the wait is shorter than 2^31 ticks.
#ifndef DRV_TIMER_H
#define DRV_TIMER_H
#include <stdint.h>
#include "drv_common.h"

drv_err_t timer_init(uint32_t tick_hz);       // 0 = one tick per clock
uint32_t  timer_tick_hz(void);
uint64_t  timer_now(void);
static inline uint32_t timer_now32(void) { return TIMER_LO; }

void delay_ticks(uint32_t ticks);
void delay_us(uint32_t us);
void delay_ms(uint32_t ms);
uint32_t timer_us_to_ticks(uint32_t us);

// Alarms. The callback runs in the timer interrupt (CLIC ID 7, level `level`).
// A periodic alarm re-arms itself as deadline += period, not now + period, so
// the period never drifts by the interrupt latency.
drv_err_t timer_alarm_at(uint64_t when, void (*cb)(void), unsigned level);
drv_err_t timer_periodic(uint32_t period_ticks, void (*cb)(void), unsigned level);
void      timer_cancel(void);

// Sleep (WFI, core clock off) until `ticks` have passed. Interrupts that are
// enabled still run while it waits. Not usable while an alarm is armed.
drv_err_t timer_sleep_ticks(uint32_t ticks);

#endif
