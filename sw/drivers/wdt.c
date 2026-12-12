// wdt.c — watchdog driver (see wdt.h)
#include "wdt.h"
#include "irq.h"

static void (*warn_cb)(void);

wdt_cause_t wdt_reset_cause(void) { return (wdt_cause_t)((WDT_STATUS >> 1) & 3u); }
void wdt_clear_cause(void) { WDT_STATUS = 0x10; }

drv_err_t wdt_start(uint32_t timeout, uint32_t window, uint32_t flags) {
    if (timeout == 0) return DRV_EINVAL;
    if (WDT_CTRL & 4u) return DRV_EBUSY;       // locked: nothing can be changed
    WDT_LOAD = timeout - 1u;                    // bites after LOAD + 1 clocks
    WDT_WINDOW = window;
    uint32_t c = 1u | (WDT_CTRL & 2u);          // EN, keep IRQ_EN if set earlier
    if (window && (flags & WDT_F_WINDOW)) c |= 8u;
    WDT_CTRL = c;                               // starts the count from LOAD
    if (flags & WDT_F_LOCK) WDT_CTRL = c | 4u;    // lock last: the settings above are final
    return DRV_OK;
}

drv_err_t wdt_start_ms(uint32_t ms, uint32_t flags) {
    uint64_t c = (uint64_t)ms * (SOC_CLK_HZ / 1000u);
    if (c == 0 || c > 0xFFFFFFFFull) return DRV_EINVAL;
    return wdt_start((uint32_t)c, 0, flags);
}

static void wdt_isr(void) {
    WDT_STATUS = 1u;                            // clear WARN
    if (warn_cb) warn_cb();
}

drv_err_t wdt_on_warning(uint32_t before, void (*cb)(void), unsigned level) {
    if (WDT_CTRL & 4u) return DRV_EBUSY;
    warn_cb = cb;
    WDT_WARN = before;
    WDT_STATUS = 1u;
    WDT_CTRL = WDT_CTRL | 2u;                   // IRQ_EN
    return irq_attach(CLIC_ID_WDT, wdt_isr, level, IRQ_LEVEL);
}
