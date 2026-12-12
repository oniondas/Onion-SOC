// lib.c — freestanding console + printf for OnionSoC (written from scratch)
#include <stdarg.h>
#include "soc.h"
#include "lib.h"

void uart_init(uint32_t bauddiv) {
    UART_BAUDDIV = bauddiv;
    UART_CTRL = 0x3;              // tx_en | rx_en
}

void uart_putc(char c) {
    while (UART_STATUS & UART_ST_TXFULL) { }
    UART_TXDATA = (uint8_t)c;
}

int uart_getc_nb(void) {
    uint32_t v = UART_RXDATA;
    return (v & 0x80000000u) ? -1 : (int)(v & 0xFF);
}

// printf and putstr send every character through lib_putc(). This weak default
// writes the UART registers directly; the driver layer (sw/drivers/console.c)
// overrides it to go through the UART driver. GCC never inlines a weak function,
// so the override takes effect even for calls inside this file.
__attribute__((weak)) void lib_putc(char c) { uart_putc(c); }

void putstr(const char *s) { while (*s) lib_putc(*s++); }

static void put_uint(uint32_t v, unsigned base, int width, char pad, int upper) {
    char buf[12];
    int n = 0;
    const char *dig = upper ? "0123456789ABCDEF" : "0123456789abcdef";
    do { buf[n++] = dig[v % base]; v /= base; } while (v);
    while (n < width) buf[n++] = pad;
    while (n) lib_putc(buf[--n]);
}

int vprintf_(const char *fmt, va_list ap) {
    for (; *fmt; fmt++) {
        if (*fmt != '%') { lib_putc(*fmt); continue; }
        fmt++;
        char pad = ' ';
        int width = 0;
        if (*fmt == '0') { pad = '0'; fmt++; }
        while (*fmt >= '0' && *fmt <= '9') width = width * 10 + (*fmt++ - '0');
        while (*fmt == 'l') fmt++;            // long == int on RV32
        switch (*fmt) {
        case 'd': {
            int32_t v = va_arg(ap, int32_t);
            if (v < 0) { lib_putc('-'); put_uint((uint32_t)(-v), 10, width ? width - 1 : 0, pad, 0); }
            else put_uint((uint32_t)v, 10, width, pad, 0);
            break;
        }
        case 'u': put_uint(va_arg(ap, uint32_t), 10, width, pad, 0); break;
        case 'x': put_uint(va_arg(ap, uint32_t), 16, width, pad, 0); break;
        case 'X': put_uint(va_arg(ap, uint32_t), 16, width, pad, 1); break;
        case 'c': lib_putc((char)va_arg(ap, int)); break;
        case 's': putstr(va_arg(ap, const char *)); break;
        case '%': lib_putc('%'); break;
        default: break;
        }
    }
    return 0;
}

int printf(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vprintf_(fmt, ap);
    va_end(ap);
    return 0;
}

void *memset(void *d, int c, size_t n) {
    uint8_t *p = d;
    while (n--) *p++ = (uint8_t)c;
    return d;
}

void *memcpy(void *d, const void *s, size_t n) {
    uint8_t *p = d;
    const uint8_t *q = s;
    while (n--) *p++ = *q++;
    return d;
}

size_t strlen(const char *s) { size_t n = 0; while (s[n]) n++; return n; }
