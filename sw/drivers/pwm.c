// pwm.c — PWM driver (see pwm.h for the maths)
#include "pwm.h"
#include "irq.h"

static uint32_t top_q = 0xFFFF;
static int center_q;
static uint32_t ctrl_q;                  // CTRL shadow: [0] EN [1] CENTER [2] IRQ_EN
static uint32_t chctrl_q;
static void (*period_cb)(void);

drv_err_t pwm_config(uint32_t freq_hz, int center, uint32_t *actual_hz) {
    if (freq_hz == 0) return DRV_EINVAL;
    uint32_t p = DIV_ROUND(SOC_CLK_HZ, freq_hz);
    uint32_t presc, top;
    if (!center) {
        if (p < 2) return DRV_EINVAL;
        presc = DIV_CEIL(p, 65536u) - 1u;
        top = DIV_ROUND(p, presc + 1u) - 1u;
    } else {
        if (p < 4) return DRV_EINVAL;
        presc = DIV_CEIL(p, 131070u) - 1u;
        top = DIV_ROUND(p, 2u * (presc + 1u));
    }
    if (presc > 0xFFFF) return DRV_EINVAL;
    top_q = top;
    center_q = center;
    ctrl_q = (ctrl_q & 4u) | (center ? 2u : 0u);
    PWM_CTRL = ctrl_q;                   // stopped: buffered values copy at once
    PWM_PRESC = presc;
    PWM_TOP = top;
    PWM_COUNT = 0;
    if (actual_hz) {
        uint32_t ticks = center ? 2u * top : top + 1u;
        *actual_hz = SOC_CLK_HZ / ((presc + 1u) * ticks);
    }
    return DRV_OK;
}

uint32_t pwm_top(void) { return top_q; }

void pwm_set_compare(unsigned ch, uint32_t cmp) { if (ch < 4) PWM_CMP(ch) = cmp; }

drv_err_t pwm_set_duty_permille(unsigned ch, uint32_t pm) {
    if (ch > 3 || pm > 1000) return DRV_EINVAL;
    uint32_t steps = center_q ? top_q : top_q + 1u;
    // pm <= 1000 and steps <= 65536, so pm * steps < 2^26: 32 bits are enough
    PWM_CMP(ch) = (pm * steps + 500u) / 1000u;
    return DRV_OK;
}

drv_err_t pwm_deadtime_ns(uint32_t ns) {
    // clocks = ceil(ns * f / 10^9) = ceil(ns * (f / 10^4) / 10^5). The longest
    // dead time is 255 clocks, i.e. under 40 us for any clock above 6.4 MHz, so
    // refusing ns > 40 000 keeps ns * (f / 10^4) inside 32 bits up to 1 GHz.
    if (ns > 40000u) return DRV_EINVAL;
    uint32_t clk = (ns * (SOC_CLK_HZ / 10000u) + 99999u) / 100000u;
    if (clk > 255) return DRV_EINVAL;
    PWM_DEADTIME = clk;
    return DRV_OK;
}

void pwm_channel(unsigned ch, int enable, unsigned flags) {
    if (ch > 3) return;
    uint32_t f = (enable ? 1u : 0u) | (flags & (PWM_CH_INVERT | PWM_CH_COMP));
    chctrl_q = (chctrl_q & ~(0xFu << (4 * ch))) | (f << (4 * ch));
    PWM_CHCTRL = chctrl_q;
}

void pwm_start(void) { ctrl_q |= 1u; PWM_STATUS = 1u; PWM_CTRL = ctrl_q; }
void pwm_stop(void)  { ctrl_q &= ~1u; PWM_CTRL = ctrl_q; }

static void pwm_isr(void) {
    PWM_STATUS = 1u;                     // W1C PERIOD: drops the level
    if (period_cb) period_cb();
}

drv_err_t pwm_on_period(void (*cb)(void), unsigned level) {
    period_cb = cb;
    if (!cb) { ctrl_q &= ~4u; PWM_CTRL = ctrl_q; irq_disable(CLIC_ID_PWM); return DRV_OK; }
    PWM_STATUS = 1u;
    ctrl_q |= 4u;
    PWM_CTRL = ctrl_q;
    return irq_attach(CLIC_ID_PWM, pwm_isr, level, IRQ_LEVEL);
}
