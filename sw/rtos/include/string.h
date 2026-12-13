// string.h — the three C library functions the FreeRTOS kernel uses, provided
// by sw/common/lib.c. OnionSoC firmware is built freestanding, without a C
// library; this shim keeps it that way.
#ifndef ONION_RTOS_STRING_H
#define ONION_RTOS_STRING_H
#include <stddef.h>
void *memset(void *d, int c, size_t n);
void *memcpy(void *d, const void *s, size_t n);
size_t strlen(const char *s);
#endif
