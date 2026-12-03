// main.c — OnionSoC v2.2 CLIC system test
//   Puts the hart in CLIC mode (mtvec[1:0] = 3) and checks, on the full SoC:
//    1. trap latency: hardware-vectored vs. common entry
//    2. nesting: a higher level preempts a running handler, an equal level waits
//    3. tail chaining: three pending interrupts served by one trap entry (mnxti)
//    4. mintthresh masks interrupts at or below it
//    5. mnlbits: the low ctl bits are priority (order) but never preempt
//    6. the machine timer as a level-triggered, hardware-vectored CLIC input
//    7. WFI wakes on a CLIC interrupt with MIE = 0, without trapping
//    8. a vector-table fetch that faults: cause 1 with mcause.minhv = 1
//    9. MRET with mcause.minhv = 1 jumps through the table entry at mepc
//   10. register map: clicinfo, mnlbits clamping, attr/ctl WARL bits
// Returns 0 (sim EXIT PASS) only if every check passes.
#include <stdint.h>
#include "soc.h"
#include "lib.h"

extern void clic_base(void);
extern void lat_isr(void);
extern uint32_t trigger(volatile uint8_t *ip);
extern uint32_t read_tp(void);
extern int vf_fault_test(volatile uint8_t *ip);
extern void vf_recover(void);
extern uint32_t mret_vec_test(void);

#define CSR_R(name) ({ uint32_t v_; __asm__ volatile("csrr %0, " #name : "=r"(v_)); v_; })
#define CSR_W(name, v) __asm__ volatile("csrw " #name ", %0" :: "r"((uint32_t)(v)))
static inline void mie_on(void)  { __asm__ volatile("csrsi mstatus, 8" ::: "memory"); }
static inline void mie_off(void) { __asm__ volatile("csrci mstatus, 8" ::: "memory"); }

// Vector table: entry i = handler address. shv entries point at interrupt
// functions (they end in MRET); the others are called by the mnxti loop.
__attribute__((aligned(128))) void (*vtab[32])(void);

volatile uint32_t irq_entries;           // incremented by clic_base per interrupt trap
static volatile uint32_t exc_count, exc_cause, exc_epc, exc_minhv;
static volatile uint32_t log_buf[16], log_n;
static volatile uint32_t ticks;
static int failures;

static void check(const char *what, int ok) {
    printf("  [%s] %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok) failures++;
}
static void logv(uint32_t v) { if (log_n < 16) log_buf[log_n++] = v; }

static void cfg(int id, uint8_t attr, uint8_t ctl, void (*h)(void)) {
    CLIC_IE(id) = 0;
    CLIC_IP(id) = 0;
    CLIC_ATTR(id) = attr;
    CLIC_CTL(id) = ctl;
    vtab[id] = h;
    // The table is read by the instruction-fetch side (I-cache), so a new entry
    // must be made visible to it like new code: FENCE.I writes back the D-cache
    // and invalidates the I-cache.
    __asm__ volatile("fence.i" ::: "memory");
    CLIC_IE(id) = 1;
}
static void off(int id) { CLIC_IE(id) = 0; CLIC_IP(id) = 0; }
static void spin(int n) { for (volatile int i = 0; i < n; i++) { } }

// ---- exceptions arrive here from clic_base
uint32_t exc_handler(uint32_t mcause, uint32_t mepc) {
    exc_count++;
    exc_cause = mcause & 0xFFF;
    exc_epc = mepc;
    exc_minhv = (mcause >> 30) & 1;
    if (exc_cause == 1 && exc_minhv) {
        // Failed table fetch. The interrupted context is gone (mepc is the
        // table address), so resume at a known point with a clean mcause:
        // minhv = 0, mpp = M, mpie = 1 (interrupts were on), mpil = 0.
        CSR_W(mcause, 0x38000001u);
        return (uint32_t)vf_recover;
    }
    printf("unexpected exception mcause=%08x mepc=%08x\n", mcause, mepc);
    sim_exit(99);
    return mepc;
}

// ---- handlers
static void nop_isr(void) { }
static void chain29(void) { logv(29); }
static void chain30(void) { logv(30); }
static void chain31(void) { logv(31); }

static void __attribute__((interrupt("machine"))) h27(void) { logv(27); }
static void __attribute__((interrupt("machine"))) h28(void) { logv(28); }
// Preemptible handler: save mepc/mcause (they hold the return state, mcause
// also mpil), re-enable interrupts, and restore both before MRET.
static void __attribute__((interrupt("machine"))) h26(void) {
    uint32_t epc = CSR_R(mepc), cause = CSR_R(mcause);
    logv(26);
    mie_on();
    CLIC_IP(28) = 1;          // same level as this handler: must wait
    CLIC_IP(27) = 1;          // higher level: preempts now
    spin(10);
    logv(126);
    mie_off();
    CSR_W(mepc, epc);
    CSR_W(mcause, cause);
}

// mnlbits = 1 test: level = ctl[7], priority = ctl[6:5]
static void __attribute__((interrupt("machine"))) p24(void) { logv(24); }
static void __attribute__((interrupt("machine"))) p25(void) { logv(25); }
static void __attribute__((interrupt("machine"))) p27(void) { logv(27); }
static void __attribute__((interrupt("machine"))) p26(void) {
    uint32_t epc = CSR_R(mepc), cause = CSR_R(mcause);
    logv(26);
    mie_on();
    CLIC_IP(25) = 1;          // same level, higher priority: must not preempt
    spin(10);
    logv(226);
    CLIC_IP(27) = 1;          // higher level: preempts
    spin(10);
    logv(126);
    mie_off();
    CSR_W(mepc, epc);
    CSR_W(mcause, cause);
}

static void __attribute__((interrupt("machine"))) timer_isr(void) {
    ticks++;
    TIMER_CMP_HI = 0xFFFFFFFFu;   // clear the (level) source
}

static int log_is(const uint32_t *want, uint32_t n) {
    if (log_n != n) return 0;
    for (uint32_t i = 0; i < n; i++) if (log_buf[i] != want[i]) return 0;
    return 1;
}
static void log_print(void) {
    printf("  order:");
    for (uint32_t i = 0; i < log_n; i++) printf(" %u", log_buf[i]);
    printf("\n");
}

int main(void) {
    uart_init(UART_DIV);
    printf("\n=== OnionSoC v2.2 CLIC test ===\n");

    // ---- 10 register map first (no interrupts involved)
    uint32_t info = CLIC_INFO;
    printf("clicinfo=%08x: %u interrupts, version %02x, %u ctl bits\n", info, info & 0x1FFF,
           (info >> 13) & 0xFF, (info >> 21) & 0xF);
    check("clicinfo: 32 interrupts, version 0.9, 3 ctl bits", info == ((3u << 21) | (0x09u << 13) | 32u));
    CLIC_CFG = 15;
    check("mnlbits clamps to 8", CLIC_CFG == 8);
    CLIC_ATTR(30) = 0xFF;
    CLIC_CTL(30) = 0x00;
    check("attr: mode reads 11, reserved bits 0", CLIC_ATTR(30) == 0xC7);
    check("ctl: low 5 bits read 1", CLIC_CTL(30) == 0x1F);
    CLIC_ATTR(30) = 0;
    CLIC_IP(30) = 1;
    check("level-triggered pending ignores writes", CLIC_IP(30) == 0);

    // ---- enter CLIC mode
    for (int i = 0; i < 32; i++) { vtab[i] = nop_isr; off(i); CLIC_ATTR(i) = CLIC_ATTR_EDGE; }
    __asm__ volatile("fence.i" ::: "memory");
    CSR_W(0x307, (uint32_t)vtab);
    CSR_W(mtvec, (uint32_t)clic_base | 3u);
    check("mtvec mode 11 (CLIC) sticks", (CSR_R(mtvec) & 3u) == 3u);
    CSR_W(0x347, 0);
    CLIC_CFG = 8;             // all 8 bits are level: level = {ctl[7:5], 11111}

    // ---- 1 latency
    printf("\n-- trap latency (software-pended edge interrupt, mcycle) --\n");
    cfg(24, CLIC_ATTR_EDGE | CLIC_ATTR_SHV, 0x40, lat_isr);
    cfg(25, CLIC_ATTR_EDGE, 0x40, nop_isr);
    uint32_t lat_shv = 0, lat_com = 0;
    mie_on();
    for (int k = 0; k < 2; k++) {            // second pass: handlers and table are cached
        uint32_t c0 = trigger(&CLIC_IP(24)); lat_shv = read_tp() - c0;
        c0 = trigger(&CLIC_IP(25));          lat_com = read_tp() - c0;
    }
    mie_off();
    printf("  store -> first handler instruction: vectored %u cycles, common entry %u cycles\n",
           lat_shv, lat_com);
    check("vectored latency <= 14 cycles", lat_shv > 0 && lat_shv <= 14);
    check("common-entry latency <= 12 cycles", lat_com > 0 && lat_com <= 12);
    off(24); off(25);

    // ---- 2 nesting
    printf("\n-- nesting: 27 (higher level) preempts 26, 28 (same level) waits --\n");
    log_n = 0;
    cfg(26, CLIC_ATTR_EDGE | CLIC_ATTR_SHV, 0x40, h26);
    cfg(27, CLIC_ATTR_EDGE | CLIC_ATTR_SHV, 0xA0, h27);
    cfg(28, CLIC_ATTR_EDGE | CLIC_ATTR_SHV, 0x40, h28);
    mie_on();
    CLIC_IP(26) = 1;
    spin(40);
    mie_off();
    log_print();
    { static const uint32_t w[] = {26, 27, 126, 28}; check("order 26, 27, 126, 28", log_is(w, 4)); }
    off(26); off(27); off(28);

    // ---- 3 tail chaining
    printf("\n-- tail chaining: three pending, one trap entry --\n");
    log_n = 0;
    cfg(29, CLIC_ATTR_EDGE, 0x40, chain29);
    cfg(30, CLIC_ATTR_EDGE, 0xA0, chain30);
    cfg(31, CLIC_ATTR_EDGE, 0x40, chain31);
    CLIC_IP(29) = 1; CLIC_IP(30) = 1; CLIC_IP(31) = 1;
    uint32_t e0 = irq_entries;
    mie_on();
    spin(20);
    mie_off();
    uint32_t entries = irq_entries - e0;
    log_print();
    printf("  trap entries: %u\n", entries);
    { static const uint32_t w[] = {30, 31, 29};
      check("order 30 (level), 31, 29 (id breaks the tie)", log_is(w, 3)); }
    check("served by one trap entry", entries == 1);
    off(29); off(30); off(31);

    // ---- 4 threshold
    printf("\n-- mintthresh --\n");
    log_n = 0;
    cfg(29, CLIC_ATTR_EDGE, 0xA0, chain29);  // level 0xBF
    CSR_W(0x347, 0xBF);
    check("mintthresh reads back", CSR_R(0x347) == 0xBF);
    CLIC_IP(29) = 1;
    mie_on();
    spin(10);
    check("level 0xBF masked by mintthresh 0xBF", log_n == 0);
    CSR_W(0x347, 0xBE);
    spin(10);
    mie_off();
    check("taken once mintthresh drops to 0xBE", log_n == 1 && log_buf[0] == 29);
    CSR_W(0x347, 0);
    off(29);

    // ---- 5 mnlbits = 1: level = ctl[7], priority = ctl[6:5]
    printf("\n-- mnlbits = 1: priority orders, only level preempts --\n");
    CLIC_CFG = 1;
    log_n = 0;
    cfg(24, CLIC_ATTR_EDGE | CLIC_ATTR_SHV, 0x40, p24);   // level 0x7F, priority 2
    cfg(25, CLIC_ATTR_EDGE | CLIC_ATTR_SHV, 0x20, p25);   // level 0x7F, priority 1
    CLIC_IP(24) = 1; CLIC_IP(25) = 1;        // both pending: higher priority (24) first
    mie_on(); spin(20); mie_off();
    { static const uint32_t w[] = {24, 25}; check("same level: higher ctl first, despite lower id", log_is(w, 2)); }
    log_n = 0;
    cfg(25, CLIC_ATTR_EDGE | CLIC_ATTR_SHV, 0x60, p25);   // level 0x7F, priority 3
    cfg(26, CLIC_ATTR_EDGE | CLIC_ATTR_SHV, 0x20, p26);   // level 0x7F, priority 1
    cfg(27, CLIC_ATTR_EDGE | CLIC_ATTR_SHV, 0x80, p27);   // level 0xFF
    mie_on();
    CLIC_IP(26) = 1;
    spin(60);
    mie_off();
    log_print();
    { static const uint32_t w[] = {26, 226, 27, 126, 25};
      check("order 26, 226, 27, 126, 25", log_is(w, 5)); }
    for (int i = 24; i < 28; i++) off(i);
    CLIC_CFG = 8;

    // ---- 6 machine timer through the CLIC (level, vectored)
    printf("\n-- machine timer as CLIC interrupt 7 (level, vectored) --\n");
    ticks = 0;
    cfg(CLIC_ID_MTI, CLIC_ATTR_SHV, 0x80, timer_isr);   // level-triggered
    mie_on();
    for (int k = 0; k < 3; k++) {
        uint32_t now = TIMER_LO;
        TIMER_CMP_HI = 0xFFFFFFFFu;
        TIMER_CMP_LO = now + 500;
        TIMER_CMP_HI = TIMER_HI;
        for (int s = 0; s < 2000 && ticks == (uint32_t)k; s++) { }
    }
    spin(50);
    mie_off();
    printf("  ticks=%u\n", ticks);
    check("3 timer interrupts, each taken once", ticks == 3);

    // ---- 7 WFI wake with MIE = 0
    printf("\n-- WFI in CLIC mode, MIE = 0 --\n");
    {
        cfg(CLIC_ID_MTI, 0, 0x80, nop_isr);              // level, not vectored
        uint32_t e1 = irq_entries;
        uint32_t m0 = TIMER_LO;
        TIMER_CMP_HI = 0xFFFFFFFFu;
        TIMER_CMP_LO = m0 + 2000;
        TIMER_CMP_HI = TIMER_HI;
        __asm__ volatile("wfi");
        uint32_t m1 = TIMER_LO;
        TIMER_CMP_HI = 0xFFFFFFFFu;
        printf("  mtime +%u\n", m1 - m0);
        check("WFI waited for the timer", m1 - m0 >= 1900);
        check("no trap taken (MIE = 0)", irq_entries == e1);
        off(CLIC_ID_MTI);
    }

    // ---- 8 table fetch fault
    printf("\n-- vector-table fetch from a non-executable region --\n");
    cfg(24, CLIC_ATTR_EDGE | CLIC_ATTR_SHV, 0x40, lat_isr);
    CSR_W(0x307, SPM_BASE);                   // uncached scratchpad: fetch faults
    exc_count = 0;
    int rec = vf_fault_test(&CLIC_IP(24));
    CSR_W(0x307, (uint32_t)vtab);
    printf("  exceptions=%u cause=%u minhv=%u mepc=%08x\n", exc_count, exc_cause, exc_minhv, exc_epc);
    check("instruction access fault, minhv = 1, mepc = table entry",
          rec == 1 && exc_count == 1 && exc_cause == 1 && exc_minhv == 1 && exc_epc == SPM_BASE + 4 * 24);
    check("interrupt was acknowledged (pending cleared)", CLIC_IP(24) == 0);
    off(24);

    // ---- 9 MRET through the table
    printf("\n-- MRET with mcause.minhv = 1 --\n");
    uint32_t r = mret_vec_test();
    check("MRET jumped to the handler named by the table entry", r == 0x5A);
    check("minhv cleared after the table fetch", ((CSR_R(mcause) >> 30) & 1) == 0);

    // ---- leave CLIC mode
    CSR_W(mtvec, (uint32_t)clic_base);
    printf("\n%s: %d failure(s)\n", failures ? "CLIC TEST FAILED" : "CLIC TEST PASSED", failures);
    return failures;
}
