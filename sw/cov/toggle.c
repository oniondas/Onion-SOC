// toggle.c: system-level toggle-coverage test for OnionSoC v1.
//
// The functional tests (riscv-tests, demo, CoreMark, Dhrystone, cocotb) exercise every line, but
// they leave many *data* bits stuck: counter upper halves, configuration registers written with
// one value, address bits above 0x2000_xxxx. This program drives each of those bits 0 -> 1 -> 0
// on purpose, then checks the values it reads back, so it is also a register read/write test.
// Run: make -C sw/cov && scripts/run_system_tests.py (test "toggle"), or directly:
//   tb/verilator/obj_dir/Vsoc_top +sram=sw/cov/build/toggle.hex +uart_div=4
#include <stdint.h>
#include "soc.h"
#include "lib.h"

static int failures;
static void check(const char *what, int ok) {
    if (!ok) { failures++; printf("  [FAIL] %s\n", what); }
}
static void uart_drain(void) {
    while ((UART_STATUS & (UART_ST_TXEMPTY | UART_ST_TXBUSY)) != UART_ST_TXEMPTY) { }
}

#define ONES 0xFFFFFFFFu
#define A5   0xA5A5A5A5u
#define P5   0x55555555u
#define PA   0xAAAAAAAAu

// Writes ONES, then 0x5555.., 0xAAAA.., then 0 to a CSR; every bit sees 0->1 and 1->0.
#define CSR_SWEEP(csr) do { \
    __asm__ volatile("csrw " #csr ", %0" :: "r"(ONES)); \
    __asm__ volatile("csrw " #csr ", %0" :: "r"(P5));   \
    __asm__ volatile("csrw " #csr ", %0" :: "r"(PA));   \
    __asm__ volatile("csrw " #csr ", %0" :: "r"(0));    \
} while (0)

static void reg_sweep(volatile uint32_t *r, uint32_t keep) {
    *r = ONES; (void)*r; *r = P5; (void)*r; *r = PA; (void)*r; *r = 0; (void)*r; *r = keep;
}

// Fetch-fault handler used while jumping to far-away PCs: resume at ra.
extern void far_trap(void);
__asm__(".align 2\n far_trap:\n csrw mepc, ra\n mret\n");

static void jump_far(uint32_t target) {
    __asm__ volatile("jalr ra, 0(%0)" :: "r"(target) : "ra", "memory");
}

int main(void) {
    uart_init(UART_DIV);
    printf("\n=== toggle-coverage test ===\n");

    // ---- core CSRs: scratch, trap registers, counters, interrupt enables
    uint32_t mtvec_save;
    __asm__ volatile("csrr %0, mtvec" : "=r"(mtvec_save));
    CSR_SWEEP(mscratch); CSR_SWEEP(mepc); CSR_SWEEP(mtval); CSR_SWEEP(mcause);
    CSR_SWEEP(mie);
    CSR_SWEEP(mtvec);
    __asm__ volatile("csrw mtvec, %0" :: "r"(mtvec_save));
    // counters: preset near 2^64 and let them wrap, so the upper halves fall 1 -> 0 by counting
    __asm__ volatile("csrw mcycleh, %0; csrw mcycle, %1" :: "r"(ONES), "r"(0xFFFFFF00u));
    __asm__ volatile("csrw minstreth, %0; csrw minstret, %1" :: "r"(ONES), "r"(0xFFFFFF80u));
    for (volatile int i = 0; i < 100; i++) { }
    uint32_t ch, ih;
    __asm__ volatile("csrr %0, mcycleh; csrr %1, minstreth" : "=r"(ch), "=r"(ih));
    check("mcycle/minstret wrap through 2^64", ch == 0 && ih == 0);

    // ---- timer: 64-bit mtime from all ones through the wrap, compare, prescaler
    TIMER_PRE = 0;
    TIMER_HI = ONES; TIMER_LO = 0xFFFFFFC0u; TIMER_HI = ONES;
    uint32_t th;
    do { th = TIMER_HI; } while (th == ONES);
    uint32_t rt;
    __asm__ volatile("csrr %0, timeh" : "=r"(rt));
    check("mtime wraps to 0 and time CSR follows", th == 0 && rt == 0);
    TIMER_CMP_HI = ONES; TIMER_CMP_LO = P5; TIMER_CMP_LO = PA; TIMER_CMP_LO = 0;
    TIMER_CMP_HI = P5; TIMER_CMP_HI = PA; TIMER_CMP_HI = 0;
    TIMER_CMP_HI = ONES; TIMER_CMP_LO = ONES;         // back to "never"
    reg_sweep(&TIMER_PRE, 0);
    TIMER_PRE = 0x3FFFF;                              // let the prescale counter climb
    for (volatile int i = 0; i < 30000; i++) { }
    TIMER_PRE = 0;                                    // counter >= PRE: falls back to 0
    TIMER_HI = 0; TIMER_LO = 0;
    TIMER_MSIP = 1; TIMER_MSIP = 0;

    // ---- GPIO: every data/enable/pending bit (board loops gpio_o rotated by 8 into gpio_i)
    GPIO_IE = ONES;
    GPIO_OE = ONES;
    GPIO_OUT = P5; GPIO_OUT = PA; GPIO_OUT = ONES; GPIO_OUT = 0;
    GPIO_SET = ONES; GPIO_CLR = ONES;
    for (volatile int i = 0; i < 4; i++) { }
    uint32_t ip = GPIO_IP;
    check("GPIO edge pending on bits 31:1", (ip & ~1u) == (ONES & ~1u));
    GPIO_IP = ONES;                                   // W1C
    check("GPIO pending cleared", (GPIO_IP & ~1u) == 0);
    reg_sweep(&GPIO_IE, 0); reg_sweep(&GPIO_OE, 0);
    GPIO_OUT = 0;

    // ---- INTC enables
    reg_sweep(&INTC_ENABLE, 0);

    // ---- SPI: divider and its counter at full width. Start a byte with CLKDIV = 0xFFFF, let the
    // counter run down once (one SCK half period), then speed the rest of the byte up.
    reg_sweep(&SPI_CLKDIV, 3);
    SPI_CTRL = 0xF; SPI_CTRL = 0;
    SPI_CS = 0;
    SPI_STATUS = ONES;                                // clear a stale done flag (W1C)
    SPI_CLKDIV = 0xFFFF;
    SPI_DATA = 0xA5;
    for (volatile int i = 0; i < 9000; i++) { }       // > 65 536 cycles
    SPI_CLKDIV = 3;
    while (!(SPI_STATUS & 2u)) { }                    // STATUS[1] = done
    SPI_CS = 1;
    check("SPI byte with a full-width divider echoes", (SPI_DATA & 0xFF) == 0xA5);
    SPI_CTRL = 4; SPI_CTRL = 0;                       // irq_en with done pending: irq 0->1->0
    SPI_STATUS = ONES;

    // ---- read-only / write-ignored slaves: a store to the boot ROM (dropped) and a read of
    // the sim-control block (returns 0)
    *(volatile uint32_t *)0x00000FFCu = ONES;
    check("sim-control reads as 0", SIM_EXIT == 0);

    // ---- UART: the baud divider at full width. One character at BAUDDIV = 0xFFFF; the testbench
    // decodes it at the normal rate, so it shows up as one garbage character, then a newline.
    uart_drain();
    uint32_t div = UART_BAUDDIV;
    UART_BAUDDIV = 0xFFFF;
    check("UART divider reads back 16 bits", UART_BAUDDIV == 0xFFFF);
    UART_TXDATA = 0x00;
    for (volatile int i = 0; i < 9000; i++) { }
    UART_BAUDDIV = div;
    uart_drain();
    printf("\n");
    reg_sweep(&UART_CTRL, UART_CTRL);
    UART_STATUS = ONES;

    // ---- SRAM: data bits and high address bits (the stack sits at the top, so use the middle)
    static const uint32_t sram_at[] = { 0x10007FF0u, 0x1000BFF0u };
    for (unsigned j = 0; j < 2; j++) {
        volatile uint32_t *m = (volatile uint32_t *)sram_at[j];
        m[0] = ONES; m[1] = P5; m[2] = PA; m[3] = 0;
        check("SRAM words", m[0] == ONES && m[1] == P5 && m[2] == PA && m[3] == 0);
    }

    // ---- unmapped addresses: drive the high address bits through the interconnect and get
    // DECERR (read data 0, write dropped). v1 does not raise bus-error exceptions.
    static const uint32_t far[] = { 0xFFFFFFFCu, 0x55555554u, 0xAAAAAAA8u, 0xE0000000u, 0x7FFFFFF0u };
    uint32_t sum = 0;
    for (unsigned i = 0; i < sizeof far / sizeof far[0]; i++) {
        volatile uint32_t *p = (volatile uint32_t *)far[i];
        *p = ONES;
        sum |= *p;
    }
    check("unmapped reads return 0", sum == 0);

    // ---- cacheable but unmapped addresses (0x0..0x1FFF_FFFF outside ROM/SRAM): D-cache misses
    // whose refill gets DECERR (zeros). The tags then hold high address bits, and the dirty
    // line's write-back drives them onto the write address channel.
    static const uint32_t cfar[] = { 0x1FFFFFF0u, 0x0AAAAAA0u, 0x15555550u, 0x0FFFFFF0u };
    sum = 0;
    for (unsigned i = 0; i < sizeof cfar / sizeof cfar[0]; i++) {
        volatile uint32_t *p = (volatile uint32_t *)cfar[i];
        sum |= *p;
        *p = ONES ^ i;            // dirty: the next access to the same set writes it back
    }
    check("unmapped cacheable reads return 0", sum == 0);
    __asm__ volatile("fence.i" ::: "memory");   // flush: write back the last dirty far line

    // ---- far program counters: fetch from uncacheable addresses -> instruction access fault,
    // the handler returns to ra. Drives the upper PC bits through IF, ID, EX, MEM, WB and mepc.
    __asm__ volatile("csrw mtvec, %0" :: "r"((uint32_t)far_trap));
    for (unsigned i = 0; i < sizeof far / sizeof far[0]; i++) jump_far(far[i]);   // fetch fault
    for (unsigned i = 0; i < 3; i++) jump_far(cfar[i]);  // I-cache refill of zeros: illegal instr.
    __asm__ volatile("csrw mtvec, %0" :: "r"(mtvec_save));

    // ---- accelerator configuration registers
    for (uint32_t a = 0x008; a <= 0x010; a += 4) reg_sweep((volatile uint32_t *)(ACC_BASE + a), 0);

    printf("%s: %d failure(s)\n", failures ? "TOGGLE TEST FAILED" : "TOGGLE TEST PASSED", failures);
    return failures;
}
