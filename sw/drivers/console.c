// console.c — where printf's characters go
//
// lib.c's printf calls lib_putc() for every character. lib.c has a weak default
// that writes the UART directly; this file replaces it so that printf goes
// through the UART driver (and therefore through the TX ring buffer when the
// driver runs in interrupt mode), or, with -DCONSOLE_SIM, to the simulator's
// PUTC register, which prints instantly and leaves the UART free for a test.
#include "drv_common.h"
#include "uart.h"

// When set, every printf character goes here instead (e.g. into a buffer, as
// the FreeRTOS layer's rtos_printf does to send a line in one piece).
void (*console_redirect)(char);

void lib_putc(char c) {
    if (console_redirect) { console_redirect(c); return; }
#ifdef CONSOLE_SIM
    SIM_PUTC = (uint8_t)c;
#else
    uart_write_byte((uint8_t)c);
#endif
}
