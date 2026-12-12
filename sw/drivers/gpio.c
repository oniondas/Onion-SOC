// gpio.c — GPIO driver (see gpio.h)
#include "gpio.h"
#include "irq.h"
#include "csr.h"

static gpio_cb_t pin_cb[32];

void gpio_toggle(uint32_t mask) {
    uint32_t s = irq_save();
    GPIO_OUT ^= mask;
    irq_restore(s);
}

// One CLIC ID serves all 32 pins, so the handler reads the pending word and
// dispatches every set bit. It clears exactly the bits it read (W1C): an edge
// on another pin that arrives after the read stays pending and re-raises the
// (level) interrupt, so it is not lost.
static void gpio_isr(void) {
    uint32_t ip = GPIO_IP;
    GPIO_IP = ip;
    while (ip) {
        unsigned pin = (unsigned)__builtin_ctz(ip);   // lowest set bit (Zbb ctz)
        ip &= ip - 1u;                                 // clear it
        if (pin_cb[pin]) pin_cb[pin](pin);
    }
}

drv_err_t gpio_irq_attach(unsigned pin, gpio_cb_t cb, unsigned level) {
    if (pin > 31) return DRV_EINVAL;
    pin_cb[pin] = cb;
    GPIO_IP = 1u << pin;                 // drop an edge seen before we cared
    GPIO_IE |= 1u << pin;
    if (!CLIC_IE(CLIC_ID_GPIO)) return irq_attach(CLIC_ID_GPIO, gpio_isr, level, IRQ_LEVEL);
    return DRV_OK;
}

void gpio_irq_detach(unsigned pin) {
    if (pin > 31) return;
    GPIO_IE &= ~(1u << pin);
    pin_cb[pin] = 0;
    if (!GPIO_IE) irq_disable(CLIC_ID_GPIO);
}
