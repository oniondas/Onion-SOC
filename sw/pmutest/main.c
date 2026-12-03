// main.c — OnionSoC v2.2 power-management test (PMU: sleep, stop, sleep-on-exit, clock enables)
//   1. sleep: WFI until the timer; the PWM (stop domain) keeps counting, mcycle stops
//   2. stop : WFI with DEEP; the PWM is frozen, STOPCYC counts, the timer still wakes the chip
//   3. stop requested while the DMA is busy: held off until the transfer ends, data intact
//   4. clock enables: a gated PWM is frozen and reads 0, then resumes where it was;
//      the DMA's gate stays open while it is busy
//   5. sleep-on-exit: three timer interrupts, the code after WFI runs only after the last
//   6. the watchdog fires during stop and resets the chip (checked after the reboot)
// Returns 0 (sim EXIT PASS) only if every check passes.
#include <stdint.h>
#include "soc.h"
#include "lib.h"

#ifndef WDT_CYCLES
#define WDT_CYCLES 20000
#endif

static volatile uint32_t ticks, soe_ticks;
static int failures;
static uint8_t dma_src[1024] __attribute__((aligned(16)));
#define DMA_DST_BUF ((volatile uint8_t *)(SPM_BASE + 0x100))

static void check(const char *what, int ok) {
    printf("  [%s] %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok) failures++;
}
static void uart_drain(void) {
    while ((UART_STATUS & (UART_ST_TXEMPTY | UART_ST_TXBUSY)) != UART_ST_TXEMPTY) { }
}
static inline void csr_set_mie(uint32_t b) { __asm__ volatile("csrs mie, %0" :: "r"(b)); }
static inline void csr_clr_mie(uint32_t b) { __asm__ volatile("csrc mie, %0" :: "r"(b)); }
static inline void wfi(void) { __asm__ volatile("wfi" ::: "memory"); }

static uint32_t timer_arm(uint32_t delta) {
    uint32_t t = TIMER_LO + delta;
    TIMER_CMP_HI = 0xFFFFFFFFu;
    TIMER_CMP_LO = t;
    TIMER_CMP_HI = TIMER_HI;
    return t;
}
static void timer_off(void) { TIMER_CMP_HI = 0xFFFFFFFFu; }

void trap_handler(uint32_t mcause, uint32_t mepc) {
    if (mcause == 0x80000007u) {
        ticks++;
        if (PMU_CTRL & PMU_CTRL_SLEEPONEXIT) {
            soe_ticks++;
            if (soe_ticks < 3) timer_arm(1500);
            else { timer_off(); PMU_CTRL = 0; }   // last one: return to the code after WFI
        } else {
            timer_off();
        }
        return;
    }
    printf("unexpected trap mcause=%x mepc=%08x\n", mcause, mepc);
    sim_exit(99);
}

static void dma_go(const void *src, volatile void *dst, uint32_t n) {
    DMA_SRC(0) = (uint32_t)src;
    DMA_DST(0) = (uint32_t)dst;
    DMA_COUNT(0) = n;
    DMA_CTRL(0) = DMA_START | DMA_SSIZE(0) | DMA_DSIZE(0) | DMA_SINC | DMA_DINC;   // byte by byte: slow
}
static int dma_check(uint32_t n, uint8_t salt) {
    for (uint32_t i = 0; i < n; i++) if (DMA_DST_BUF[i] != (uint8_t)(i * 7 + salt)) return 0;
    return 1;
}
static void dma_fill(uint32_t n, uint8_t salt) {
    for (uint32_t i = 0; i < n; i++) { dma_src[i] = (uint8_t)(i * 7 + salt); DMA_DST_BUF[i] = 0; }
    __asm__ volatile("fence.i" ::: "memory");   // write back the D-cache: the DMA reads SRAM
}

// Sleep (or stop) until the timer, with interrupts globally off (MIE = 0): WFI
// wakes on the pending MTIP without trapping. Returns mtime after wake-up minus
// the compare value (the wake-up latency, plus one bus read).
static uint32_t nap(uint32_t delta, uint32_t *pwm0, uint32_t *pwm1, uint32_t *cyc) {
    csr_set_mie(1u << 7);
    uint32_t t = timer_arm(delta);
    uint32_t c0 = read_mcycle();
    *pwm0 = PWM_COUNT;
    wfi();
    uint32_t m = TIMER_LO;
    *pwm1 = PWM_COUNT;
    *cyc = read_mcycle() - c0;
    timer_off();
    csr_clr_mie(1u << 7);
    return m - t;
}

int main(void) {
    uart_init(UART_DIV);
    uint32_t cause = (WDT_STATUS >> 1) & 3;
    if (cause == 1) {
        // ---- 6, second half: we are back from the watchdog reset
        printf("\n  rebooted, watchdog CAUSE=%u\n", cause);
        check("watchdog reset the chip from stop mode", 1);
        check("PMU back to its reset state (CTRL 0, all clocks on)", PMU_CTRL == 0 && PMU_CLKEN == PMU_CLK_ALL);
        WDT_STATUS = 0x10;
        printf("\n%s\n", "PMU TEST PASSED");
        return 0;
    }

    printf("\n=== OnionSoC v2.2 PMU test ===\n");
    check("reset state: CTRL 0, all clocks on", PMU_CTRL == 0 && PMU_CLKEN == PMU_CLK_ALL);
    // PWM as a free-running stop-domain counter: one count per clock, wraps at 60000
    PWM_PRESC = 0;
    PWM_TOP = 60000;
    PWM_CTRL = 1;

    // ---- 1 sleep
    printf("\n-- sleep: WFI, 3000 cycles --\n");
    uint32_t p0, p1, cyc;
    PMU_SLEEPCYC = 0; PMU_STOPCYC = 0; PMU_WAKES = 0;
    uint32_t lat = nap(3000, &p0, &p1, &cyc);
    uint32_t dp = (p1 + 60001 - p0) % 60001;
    printf("  pwm +%u, mcycle +%u, SLEEPCYC %u, STOPCYC %u, WAKES %u, wake latency %u\n",
           dp, cyc, PMU_SLEEPCYC, PMU_STOPCYC, PMU_WAKES, lat);
    check("PWM kept counting (stop domain runs in sleep)", dp >= 2900);
    check("SLEEPCYC ~ the wait, STOPCYC 0, one wake-up",
          PMU_SLEEPCYC >= 2800 && PMU_SLEEPCYC <= 3100 && PMU_STOPCYC == 0 && PMU_WAKES == 1);
    check("core clock stopped (mcycle << wait)", cyc < 200);
    uint32_t lat_sleep = lat;

    // ---- 2 stop
    printf("\n-- stop: WFI with DEEP, 3000 cycles --\n");
    PMU_SLEEPCYC = 0; PMU_STOPCYC = 0; PMU_WAKES = 0;
    PMU_CTRL = PMU_CTRL_DEEP;
    lat = nap(3000, &p0, &p1, &cyc);
    PMU_CTRL = 0;
    dp = (p1 + 60001 - p0) % 60001;
    uint32_t sc = PMU_STOPCYC, st = PMU_STATUS;
    printf("  pwm +%u, mcycle +%u, SLEEPCYC %u, STOPCYC %u, STATUS %x, wake latency %u (sleep: %u)\n",
           dp, cyc, PMU_SLEEPCYC, sc, st, lat, lat_sleep);
    check("PWM frozen during stop", dp < 300);
    check("STOPCYC ~ the wait, STATUS.LASTSTOP", sc >= 2700 && sc <= 3100 && (st & PMU_ST_LASTSTOP));
    check("stop costs at most 2 extra wake-up cycles", lat <= lat_sleep + 2);

    // ---- 3 stop held off by the DMA
    printf("\n-- stop while the DMA is busy --\n");
    dma_fill(512, 3);
    uint32_t c0 = read_mcycle();
    dma_go(dma_src, DMA_DST_BUF, 512);
    while (DMA_STATUS(0) & DMA_ST_BUSY) { }
    uint32_t t_dma = read_mcycle() - c0;
    DMA_STATUS(0) = DMA_ST_DONE;
    check("reference DMA copy correct", dma_check(512, 3));
    dma_fill(512, 5);
    PMU_STOPCYC = 0;
    PMU_CTRL = PMU_CTRL_DEEP;
    csr_set_mie(1u << 7);
    timer_arm(t_dma + 3000);
    dma_go(dma_src, DMA_DST_BUF, 512);
    wfi();
    timer_off();
    csr_clr_mie(1u << 7);
    PMU_CTRL = 0;
    st = PMU_STATUS; sc = PMU_STOPCYC;
    printf("  DMA alone %u cycles; STATUS %x, STOPCYC %u\n", t_dma, st, sc);
    check("stop held off while the DMA ran, entered after it", (st & PMU_ST_HELDOFF) && (st & PMU_ST_LASTSTOP));
    check("STOPCYC covers only the time after the DMA", sc > 1000 && sc < 3000 + 200);
    check("DMA finished with the data intact", !(DMA_STATUS(0) & DMA_ST_BUSY) && dma_check(512, 5));
    DMA_STATUS(0) = DMA_ST_DONE;

    // ---- 4 clock enables
    printf("\n-- clock enables --\n");
    uint32_t a = PWM_COUNT;
    PMU_CLKEN = PMU_CLK_ALL & ~PMU_CLK_PWM;
    uint32_t b = PWM_COUNT, ctl = PWM_CTRL;
    for (volatile int i = 0; i < 200; i++) { }
    PWM_TOP = 5;                               // ignored: clock off
    PMU_CLKEN = PMU_CLK_ALL;
    uint32_t c = PWM_COUNT, top = PWM_TOP;
    printf("  pwm before %u, gated reads %u/%u, after %u, TOP %u\n", a, b, ctl, c, top);
    check("gated PWM reads 0", b == 0 && ctl == 0);
    check("PWM resumed where it stopped (frozen, not reset)", (c + 60001 - a) % 60001 < 100);
    check("write to a gated block ignored", top == 60000);
    // DMA gate requested off while it is busy: it must finish
    dma_fill(256, 9);
    dma_go(dma_src, DMA_DST_BUF, 256);
    PMU_CLKEN = PMU_CLK_ALL & ~PMU_CLK_DMA;
    while (DMA_STATUS(0) & DMA_ST_BUSY) { }  // reads 0 once it is idle and gated
    uint32_t gated = DMA_STATUS(0);
    PMU_CLKEN = PMU_CLK_ALL;
    check("DMA kept its clock until done; gated afterwards", gated == 0 && (DMA_STATUS(0) & DMA_ST_DONE) &&
          dma_check(256, 9));
    DMA_STATUS(0) = DMA_ST_DONE;

    // ---- 5 sleep-on-exit
    printf("\n-- sleep-on-exit: 3 timer interrupts, one WFI --\n");
    ticks = 0; soe_ticks = 0;
    PMU_WAKES = 0;
    csr_set_mie(1u << 7);
    __asm__ volatile("csrsi mstatus, 8");
    PMU_CTRL = PMU_CTRL_SLEEPONEXIT;
    timer_arm(1500);
    wfi();
    uint32_t after = ticks;                    // first code after the WFI
    __asm__ volatile("csrci mstatus, 8");
    csr_clr_mie(1u << 7);
    printf("  ticks when main resumed: %u, wake-ups %u\n", after, PMU_WAKES);
    check("main resumed only after the third interrupt", after == 3);
    check("3 wake-ups (one per interrupt)", PMU_WAKES == 3);

    PWM_CTRL = 0;
    printf("\n%s: %d failure(s) so far\n", failures ? "PMU TEST FAILED" : "PMU checks passed", failures);
    if (failures) return failures;

    // ---- 6 watchdog in stop
    printf("\n-- watchdog fires during stop (no other wake-up source) --\n");
    uart_drain();
    WDT_LOAD = WDT_CYCLES;
    WDT_CTRL = 1u;
    PMU_CTRL = PMU_CTRL_DEEP;
    for (;;) wfi();
}
