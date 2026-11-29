/* onion_dhry.c — Dhrystone harness support for OnionSoC (written for this SoC). */
#include "util.h"
#include "soc.h"
static uint32_t c0, i0;
void setStats(int enable) {
    if (enable) { uart_init(UART_DIV); i0 = read_minstret(); c0 = read_mcycle(); return; }
    uint32_t c = read_mcycle() - c0, i = read_minstret() - i0;
    uint32_t runs = NUMBER_OF_RUNS_ONION;
    /* DMIPS/MHz = runs / cycles * 1e6 / 1757 (VAX 11/780 = 1757 Dhrystones/s) */
    uint32_t milli = (uint32_t)(((unsigned long long)runs * 1000000ull * 1000ull) / ((unsigned long long)c * 1757ull));
    printf("ONION: runs=%u cycles=%u instret=%u cycles/run=%u\n", runs, c, i, c / runs);
    printf("ONION: CPI=%u.%03u DMIPS/MHz=%u.%03u\n", c / i, (uint32_t)(((unsigned long long)(c % i) * 1000) / i),
           milli / 1000, milli % 1000);
}
char *strcpy(char *d, const char *s) { char *r = d; while ((*d++ = *s++)) {} return r; }
int strcmp(const char *a, const char *b) {
    while (*a && *a == *b) { a++; b++; }
    return (unsigned char)*a - (unsigned char)*b;
}
