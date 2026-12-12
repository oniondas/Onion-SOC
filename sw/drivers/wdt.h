// wdt.h — windowed watchdog driver
//
// Hardware (rtl/periph/wdt.sv, docs/v2/wdt.md): a 32-bit down-counter loaded
// with LOAD on enable and on each good kick; at 0 it resets the SoC. It counts
// clocks (no prescaler): timeout = (LOAD + 1) / f_clk, so at 100 MHz the longest
// is 2^32 clocks = 42.9 s, at 71.43 MHz 60.1 s.
//   * Window: with WINDOW_EN, a kick while COUNT > WINDOW is "too early" and also
//     resets. A runaway loop that still happens to call wdt_kick() kicks too
//     often, and the window catches that; a plain timeout cannot.
//   * Key: KICK must be written with 0xC0FFEE00; any other value resets at once
//     (catches a wild pointer that lands on the register).
//   * Warning: STATUS.WARN (and the interrupt, CLIC ID 22) when COUNT passes
//     WARN, so firmware can save a crash record before the bite.
//   * LOCK: once set, configuration ignores writes until the next reset.
//   * CAUSE survives the reset it causes (the block sees only power-on reset),
//     so firmware can ask after boot why it rebooted.
#ifndef DRV_WDT_H
#define DRV_WDT_H
#include <stdint.h>
#include "drv_common.h"

typedef enum { WDT_CAUSE_NONE = 0, WDT_CAUSE_TIMEOUT = 1, WDT_CAUSE_EARLY = 2, WDT_CAUSE_BADKEY = 3 } wdt_cause_t;

#define WDT_F_LOCK   1u
#define WDT_F_WINDOW 2u

wdt_cause_t wdt_reset_cause(void);
void        wdt_clear_cause(void);
// timeout and window in clock cycles; window = 0 means no window; warn = 0 none.
drv_err_t   wdt_start(uint32_t timeout_cycles, uint32_t window_cycles, uint32_t flags);
drv_err_t   wdt_start_ms(uint32_t ms, uint32_t flags);
drv_err_t   wdt_on_warning(uint32_t cycles_before_bite, void (*cb)(void), unsigned level);
static inline void     wdt_kick(void)      { WDT_KICK = WDT_KEY; }
static inline uint32_t wdt_remaining(void) { return WDT_COUNT; }

#endif
