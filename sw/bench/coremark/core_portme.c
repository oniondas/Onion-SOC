/* core_portme.c — OnionSoC port of CoreMark (written for this SoC). */
#include <stdarg.h>
#include "coremark.h"
#include "soc.h"
#include "lib.h"

volatile ee_s32 seed1_volatile = 0x0;
volatile ee_s32 seed2_volatile = 0x0;
volatile ee_s32 seed3_volatile = 0x66;
volatile ee_s32 seed4_volatile = ITERATIONS;
volatile ee_s32 seed5_volatile = 0;
ee_u32 default_num_contexts = 1;

static CORE_TICKS t0, t1;
static ee_u32 i0, i1;
void start_time(void) { i0 = read_minstret(); t0 = read_mcycle(); }
void stop_time(void)  { t1 = read_mcycle(); i1 = read_minstret(); }
CORE_TICKS get_time(void) { return t1 - t0; }
/* "seconds" are reported in cycles; scores are converted to CoreMark/MHz below */
secs_ret time_in_secs(CORE_TICKS ticks) { return ticks / 1000000; }

int ee_printf(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vprintf_(fmt, ap);
    va_end(ap);
    return 0;
}

void portable_init(core_portable *p, int *argc, char *argv[]) {
    (void)argc; (void)argv;
    uart_init(UART_DIV);
    p->portable_id = 1;
}

void portable_fini(core_portable *p) {
    ee_u32 cyc = t1 - t0, ins = i1 - i0;
    p->portable_id = 0;
    /* CoreMark/MHz = iterations / (cycles / 1e6). Printed with 3 decimals. */
    ee_u32 milli = (ee_u32)(((unsigned long long)ITERATIONS * 1000000ull * 1000ull) / cyc);
    ee_printf("ONION: iterations=%u cycles=%u instret=%u\n", (ee_u32)ITERATIONS, cyc, ins);
    ee_printf("ONION: CPI=%u.%03u CoreMark/MHz=%u.%03u\n", cyc / ins, (ee_u32)(((unsigned long long)(cyc % ins) * 1000) / ins),
              milli / 1000, milli % 1000);
}
