// timer.c — machine timer driver (see timer.h for the maths)
#include "timer.h"
#include "irq.h"
#include "csr.h"

static uint32_t tick_hz = SOC_CLK_HZ;
static uint32_t ticks_per_us_q16;      // tick_hz / 10^6 in 16.16 fixed point

// tick_hz / 10^6 as a 16.16 fixed-point number, without a 64-bit division:
// tick_hz = a 10^6 + r, so the value is (a << 16) + r 65536 / 10^6, and
// 65536 / 10^6 = 4096 / 62500, where r 4096 < 2^32 fits in 32 bits.
static void update_q16(void) {
    uint32_t a = tick_hz / 1000000u, r = tick_hz % 1000000u;
    ticks_per_us_q16 = (a << 16) + (r * 4096u + 62499u) / 62500u;
}
static void (*alarm_cb)(void);
static uint64_t alarm_deadline;
static uint32_t alarm_period;          // 0 = one-shot

drv_err_t timer_init(uint32_t hz) {
    uint32_t pre = hz ? DIV_ROUND(SOC_CLK_HZ, hz) - 1u : 0u;
    if (hz > SOC_CLK_HZ) return DRV_EINVAL;
    TIMER_CMP_HI = 0xFFFFFFFFu;        // no match while we change things
    TIMER_PRE = pre;
    tick_hz = SOC_CLK_HZ / (pre + 1u);
    update_q16();
    return DRV_OK;
}

uint32_t timer_tick_hz(void) { return tick_hz; }

uint64_t timer_now(void) {
    // Same hi-lo-hi pattern as cycles64() in csr.h: guards against the low word
    // carrying into the high word between the two bus reads.
    uint32_t hi, lo, hi2;
    do {
        hi = TIMER_HI;
        lo = TIMER_LO;
        hi2 = TIMER_HI;
    } while (hi != hi2);
    return ((uint64_t)hi << 32) | lo;
}

uint32_t timer_us_to_ticks(uint32_t us) {
    // ticks = us * tick_hz / 10^6 = (us * ticks_per_us_q16) >> 16, rounded up.
    // A 32x32 -> 64-bit multiply is two instructions (mul, mulhu); the
    // division it replaces would be a libgcc call of ~1 KB and ~100 cycles.
    if (!ticks_per_us_q16) update_q16();
    return (uint32_t)(((uint64_t)us * ticks_per_us_q16 + 0xFFFFu) >> 16);
}

void delay_ticks(uint32_t ticks) {
    // We start somewhere inside the current tick, so waiting for the counter to
    // advance by N can take as little as N - 1 full ticks. Waiting for N + 1
    // edges guarantees at least N ticks (and at most N + 1). With one tick per
    // clock the partial tick is irrelevant, so no extra tick is added.
    uint32_t end = TIMER_LO + ticks + (TIMER_PRE ? 1u : 0u);
    while ((int32_t)(TIMER_LO - end) < 0) { }
}
void delay_us(uint32_t us) { delay_ticks(timer_us_to_ticks(us)); }
void delay_ms(uint32_t ms) { while (ms--) delay_us(1000); }

// Writing a 64-bit compare with two 32-bit stores: set HI to all ones first so
// that the intermediate value {old HI, new LO} can never be <= mtime and fire a
// false interrupt; then LO; then the real HI.
static void set_cmp(uint64_t t) {
    TIMER_CMP_HI = 0xFFFFFFFFu;
    TIMER_CMP_LO = (uint32_t)t;
    TIMER_CMP_HI = (uint32_t)(t >> 32);
}

static void timer_isr(void) {
    if (alarm_period) {
        alarm_deadline += alarm_period;
        set_cmp(alarm_deadline);       // re-arm first: the level clears now
    } else {
        TIMER_CMP_HI = 0xFFFFFFFFu;    // one-shot: never again
        CLIC_IE(CLIC_ID_MTI) = 0;
    }
    if (alarm_cb) alarm_cb();
}

drv_err_t timer_alarm_at(uint64_t when, void (*cb)(void), unsigned level) {
    alarm_cb = cb;
    alarm_period = 0;
    alarm_deadline = when;
    set_cmp(when);
    return irq_attach(CLIC_ID_MTI, timer_isr, level, IRQ_LEVEL);
}

drv_err_t timer_periodic(uint32_t period, void (*cb)(void), unsigned level) {
    if (!period) return DRV_EINVAL;
    alarm_cb = cb;
    alarm_period = period;
    alarm_deadline = timer_now() + period;
    set_cmp(alarm_deadline);
    return irq_attach(CLIC_ID_MTI, timer_isr, level, IRQ_LEVEL);
}

void timer_cancel(void) {
    CLIC_IE(CLIC_ID_MTI) = 0;
    TIMER_CMP_HI = 0xFFFFFFFFu;
    alarm_period = 0;
    alarm_cb = 0;
}

drv_err_t timer_sleep_ticks(uint32_t ticks) {
    if (alarm_cb) return DRV_EBUSY;
    uint64_t end = timer_now() + ticks;
    set_cmp(end);
    // WFI wakes when an *enabled* interrupt is pending, even with MIE = 0. So
    // enable the timer's ID but leave its handler out: with MIE = 0 no trap is
    // taken, the core just wakes and we look at the clock again. Other enabled
    // interrupts also wake it; if MIE was on they run before we return here.
    uint32_t ie = CLIC_IE(CLIC_ID_MTI);
    CLIC_IE(CLIC_ID_MTI) = 1;
    uint32_t s = irq_save();
    while (timer_now() < end) {
        wfi();
        irq_restore(s);                // let pending handlers run (if MIE was on)
        s = irq_save();
    }
    irq_restore(s);
    TIMER_CMP_HI = 0xFFFFFFFFu;
    CLIC_IE(CLIC_ID_MTI) = (uint8_t)ie;
    return DRV_OK;
}
