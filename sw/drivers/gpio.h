// gpio.h — 32 general-purpose I/O pins
//
// Hardware (rtl/periph/gpio.sv): OUT, OE (1 = drive), IN (through a 2-flop
// synchroniser, so a pin change is visible 2-3 clocks later), and a rising-edge
// detector per pin with IE (enable) and IP (pending, write 1 to clear).
//
// Why SET/CLR registers matter: changing one pin with OUT |= m is a
// read-modify-write (lw, or, sw). If an interrupt handler changes another pin
// of OUT between the lw and the sw, the main code writes the old value back and
// the handler's change is lost. GPIO_SET / GPIO_CLR change only the 1 bits of
// the written value in a single store, so gpio_set()/gpio_clear()/gpio_write()
// are interrupt-safe without disabling interrupts. There is no TOGGLE register,
// so gpio_toggle() has to do a read-modify-write and masks interrupts for those
// three instructions.
#ifndef DRV_GPIO_H
#define DRV_GPIO_H
#include <stdint.h>
#include "drv_common.h"

typedef void (*gpio_cb_t)(unsigned pin);

static inline void gpio_output(uint32_t mask)  { GPIO_OE |= mask; }
static inline void gpio_input(uint32_t mask)   { GPIO_OE &= ~mask; }
static inline void gpio_set(uint32_t mask)     { GPIO_SET = mask; }
static inline void gpio_clear(uint32_t mask)   { GPIO_CLR = mask; }
static inline uint32_t gpio_read(void)         { return GPIO_IN; }
static inline void gpio_write(uint32_t mask, uint32_t value) {
    GPIO_SET = value & mask;
    GPIO_CLR = ~value & mask;
}
void gpio_toggle(uint32_t mask);

// Rising-edge interrupt on one pin; cb(pin) runs in the GPIO interrupt (CLIC ID 17).
drv_err_t gpio_irq_attach(unsigned pin, gpio_cb_t cb, unsigned level);
void gpio_irq_detach(unsigned pin);

#endif
