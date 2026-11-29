/* util.h — OnionSoC shim replacing riscv-tests' benchmark util.h (written for this SoC). */
#ifndef __UTIL_H
#define __UTIL_H
#include <stdint.h>
#include "lib.h"
#define read_csr(reg) ({ unsigned long __v; __asm__ volatile("csrr %0, " #reg : "=r"(__v)); __v; })
void setStats(int enable);
void debug_printf(const char *fmt, ...);
char *strcpy(char *d, const char *s);
int strcmp(const char *a, const char *b);
#endif
