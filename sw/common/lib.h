// lib.h — tiny freestanding support library for OnionSoC firmware
#ifndef ONION_LIB_H
#define ONION_LIB_H
#include <stdint.h>
#include <stddef.h>
#include <stdarg.h>
void uart_init(uint32_t bauddiv);
void uart_putc(char c);
int  uart_getc_nb(void);          // -1 if no byte
void putstr(const char *s);
void lib_putc(char c);          // weak: the driver layer overrides it
int  printf(const char *fmt, ...);
int  vprintf_(const char *fmt, va_list ap);
void *memset(void *d, int c, size_t n);
void *memcpy(void *d, const void *s, size_t n);
size_t strlen(const char *s);
#endif
