// buttons.c — GPIO edge interrupts through the interrupt controller
//
//   BTN0      rising edge -> GPIO IRQ -> INTC -> MEIP -> count + 1
//   BTN1      rising edge -> count = 0
//   SW0 = 0   LEDs show the count in binary
//   SW0 = 1   LEDs mirror SW7..SW0 (polled echo loop)
//   HEX1:0    count in hex
// Each press is reported on the UART with the chip time and the number of
// cycles from the interrupt being taken to the handler running C code.
#include "board.h"

static volatile uint32_t count, events, last_src, irq_t;

void trap_handler(uint32_t mcause, uint32_t mepc) {
    uint32_t t = mtime_lo();
    if ((int32_t)mcause < 0 && (mcause & 0x1F) == 11) {     // machine external interrupt
        uint32_t id = INTC_CLAIM;
        if (id == IRQ_SRC_GPIO) {
            uint32_t ip = GPIO_IP;
            if (ip & BTN0) count++;
            if (ip & BTN1) count = 0;
            GPIO_IP = ip;                                    // write-1-to-clear
            last_src = ip; irq_t = t; events++;
        }
        return;
    }
    printf("\nunexpected trap mcause=%x mepc=%x\n", mcause, mepc);
    for (;;) { }
}

int main(void) {
    uart_init(BAUDDIV);
    GPIO_OE = LED_MASK | HEX_MASK;
    printf("\n== OnionSoC buttons + GPIO interrupts ==\n");
    printf("BTN0 = count up, BTN1 = reset, SW0 = LEDs echo the switches\n\n");
    GPIO_IP = 0xFFFFFFFFu;
    GPIO_IE = BTN0 | BTN1;                  // rising-edge detect on both buttons
    INTC_ENABLE = 1u << IRQ_SRC_GPIO;
    csr_set_mie(MIE_MEIE);
    irq_on();
    uint32_t seen = 0, polls = 0;
    for (;;) {
        uint32_t in = gpio_in();
        uint32_t sw = SW(in);
        leds((sw & 1) ? sw : count);
        hex2(count);
        polls++;
        if (events != seen) {
            seen = events;
            printf("[irq] %s rising edge at t=", (last_src & BTN1) ? "BTN1" : "BTN0");
            print_time(irq_t);
            printf("  count=%u  (main loop polled the switches %u times since last)\n", count, polls);
            polls = 0;
        }
    }
}
