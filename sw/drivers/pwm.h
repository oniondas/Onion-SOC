// pwm.h — 4-channel PWM timer with complementary outputs and dead time
//
// Hardware (rtl/periph/pwm.sv, docs/v2/pwm.md): one 16-bit counter stepped every
// PRESC+1 clocks; edge-aligned counts 0..TOP, center-aligned 0..TOP..1. Each
// channel's output is high while count < CMP (up) / count <= CMP (down). TOP
// and CMP are double-buffered: a new value takes effect at the next period
// start, so changing the duty never makes a runt or double pulse.
//
// Frequency maths, with P = f_clk / f_pwm clocks per PWM period:
//   edge-aligned  : P = (PRESC + 1)(TOP + 1)      resolution TOP + 1 steps
//   center-aligned: P = (PRESC + 1) 2 TOP         resolution TOP steps
//   The driver picks the SMALLEST prescaler that lets TOP fit in 16 bits,
//   because that gives the finest duty resolution:
//     edge   : PRESC = ceil(P / 65536) - 1,   TOP = round(P / (PRESC + 1)) - 1
//     center : PRESC = ceil(P / 131070) - 1,  TOP = round(P / (2 (PRESC + 1)))
//   Example, 100 MHz, 20 kHz edge-aligned: P = 5000, PRESC 0, TOP 4999,
//   so the duty has 5000 steps (0.02 %). 50 Hz servo: P = 2 000 000, PRESC 30,
//   TOP 64515 (exact period 50.0002 Hz).
// Duty: edge duty = CMP / (TOP + 1); center duty = CMP / TOP.
// Dead time: DEADTIME clocks (not ticks), 0..255: ceil(ns * f_clk / 1e9).
#ifndef DRV_PWM_H
#define DRV_PWM_H
#include <stdint.h>
#include "drv_common.h"

#define PWM_CH_INVERT   2u     // flags for pwm_channel()
#define PWM_CH_COMP     4u     // complementary output on pwm_n with dead time

drv_err_t pwm_config(uint32_t freq_hz, int center, uint32_t *actual_hz);
drv_err_t pwm_set_duty_permille(unsigned ch, uint32_t permille);
void      pwm_set_compare(unsigned ch, uint32_t cmp);
uint32_t  pwm_top(void);
drv_err_t pwm_deadtime_ns(uint32_t ns);
void      pwm_channel(unsigned ch, int enable, unsigned flags);
void      pwm_start(void);
void      pwm_stop(void);
// cb runs in the PWM interrupt (CLIC ID 21) once per period (at count = 0).
drv_err_t pwm_on_period(void (*cb)(void), unsigned level);

#endif
