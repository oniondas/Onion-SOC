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

    // ---- v2.1: v2 peripherals' configuration registers (the v1 test predates them).
    // Every bit of each writable register sees 0 -> 1 -> 0, and the read path returns it.
    // WDT: only while disabled and unlocked (CTRL is left 0, so it never starts or locks).
    reg_sweep(&I2C_PRESCALE, 0); reg_sweep(&I2C_TXDATA, 0);
    reg_sweep(&PWM_PRESC, 0); reg_sweep(&PWM_TOP, 0); reg_sweep(&PWM_DEADTIME, 0);
    reg_sweep(&PWM_CHCTRL, 0);
    for (int i = 0; i < 4; i++) reg_sweep(&PWM_CMP(i), 0);
    reg_sweep(&WDT_LOAD, 0xFFFF); reg_sweep(&WDT_WINDOW, 0); reg_sweep(&WDT_WARN, 0);
    for (int c = 0; c < 2; c++) { reg_sweep(&DMA_SRC(c), 0); reg_sweep(&DMA_DST(c), 0); reg_sweep(&DMA_COUNT(c), 0); }
    check("WDT LOAD read-back", WDT_LOAD == 0xFFFF);
    // WDT counter: start it at 0xFFFF_FFFF, then restart it at 0x1_0000 and 0xFFFF, stopping it
    // each time long before it could reach 0 (CTRL.EN = 0, no LOCK: a disabled dog never bites).
    {
        static const uint32_t loads[] = { 0xFFFFFFFFu, 0x00010000u, 0x0000FFFFu };
        for (int i = 0; i < 3; i++) {
            WDT_LOAD = loads[i]; WDT_CTRL = 1;
            for (volatile int k = 0; k < 4; k++) { }
            uint32_t c = WDT_COUNT;
            WDT_CTRL = 0;
            check("WDT counts down from LOAD", c < loads[i] && loads[i] - c < 1000u);
        }
        WDT_LOAD = 0xFFFF;
    }

    // ---- v2.1: PWM prescaler counter: count through all 16 bits once (PRESC = 0xFFFF, one
    // tick after 65 536 clocks), then stop. The functional tests only use small prescalers.
    PWM_PRESC = 0xFFFF; PWM_TOP = 1; PWM_CTRL = 1;
    for (uint32_t t0 = read_mcycle(); read_mcycle() - t0 < 70000u; ) { }
    check("PWM counter ticked with the maximum prescaler", PWM_COUNT != 0 || (PWM_STATUS & 1));
    PWM_CTRL = 0; PWM_PRESC = 0; PWM_TOP = 0;

    // ---- v2.1: DMA bus-error path. A transfer from and to unmapped addresses gets DECERR:
    // the channel must stop with STATUS.ERR, and the high source/destination address bits go
    // out on the DMA's AXI address channels.
    {
        static volatile uint32_t buf[4];
        const uint32_t cfg = DMA_SSIZE(2) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC | DMA_START;
        static const uint32_t bad[2][2] = { { 0xAAAAAAA0u, 0 }, { 0, 0x55555550u } };
        for (int c = 0; c < 2; c++) {
            DMA_SRC(c) = bad[c][0] ? bad[c][0] : (uint32_t)buf;
            DMA_DST(c) = bad[c][1] ? bad[c][1] : (uint32_t)buf;
            DMA_COUNT(c) = 4;
            DMA_CTRL(c) = cfg;
            while (DMA_STATUS(c) & DMA_ST_BUSY) { }
            check("DMA DECERR sets STATUS.ERR", (DMA_STATUS(c) & DMA_ST_ERR) != 0);
            DMA_STATUS(c) = 6;    // clear DONE and ERR
            check("DMA status clears", (DMA_STATUS(c) & (DMA_ST_ERR | DMA_ST_DONE)) == 0);
        }
    }

    // ---- v2.1: DMA register writes while a channel is busy must be ignored (the transfer
    // in flight keeps its configuration), and writes to the unused offsets do nothing.
    {
        // buffers in the uncached scratchpad: the D-cache is not coherent with the DMA
        volatile uint32_t *src = (volatile uint32_t *)(SPM_BASE + 0x1000);
        volatile uint32_t *dst = (volatile uint32_t *)(SPM_BASE + 0x1100);
        for (int i = 0; i < 64; i++) { src[i] = 0x5A000000u + i; dst[i] = 0; }
        DMA_SRC(0) = (uint32_t)src; DMA_DST(0) = (uint32_t)dst; DMA_COUNT(0) = 64;
        DMA_CTRL(0) = DMA_SSIZE(2) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC | DMA_START;
        DMA_SRC(0) = 0; DMA_DST(0) = 0; DMA_COUNT(0) = 1;   // all ignored while busy
        DMA_CTRL(0) = 0;
        check("DMA still busy after writes to its registers", (DMA_STATUS(0) & DMA_ST_BUSY) != 0);
        while (DMA_STATUS(0) & DMA_ST_BUSY) { }
        int ok = 1;
        for (int i = 0; i < 64; i++) if (dst[i] != 0x5A000000u + (uint32_t)i) ok = 0;
        check("DMA transfer unaffected by writes while busy", ok);
        DMA_STATUS(0) = 6;
        DMA_CTRL(0) = DMA_SINC | DMA_DINC;                   // configure without START: stays idle
        check("DMA CTRL write without START stays idle", (DMA_STATUS(0) & DMA_ST_BUSY) == 0);
        DMA_CTRL(0) = 0;
        for (uint32_t o = 0x14; o <= 0x1C; o += 4) REG32(DMA_BASE + o) = ONES;
        check("DMA unused offsets do nothing", (DMA_STATUS(0) & (DMA_ST_BUSY | DMA_ST_ERR)) == 0);
    }

    // ---- v2.1: unused register offsets: writes are ignored, reads return 0
    REG32(TIMER_BASE + 0x1C) = ONES;
    REG32(GPIO_BASE + 0x1C) = ONES;
    REG32(PWM_BASE + 0x1C) = ONES;
    REG32(PWM_BASE + 0x30) = ONES;
    check("GPIO unaffected by an unused-offset write", GPIO_OUT == 0);
    check("UART unused offset reads 0", REG32(UART_BASE + 0x1C) == 0);

    // ---- v2.1: accelerator ReLU clamps a negative result to 0 (dot product -3 * 5)
    ACC_STATUS = ACC_ST_DONE;
    ACC_XBUF(0) = (uint16_t)5; ACC_WBUF(0) = (uint16_t)-3;
    ACC_LEN = 1; ACC_TAPS = 1; ACC_SHIFT = 0;
    ACC_CTRL = ACC_CTRL_START;
    while (!(ACC_STATUS & ACC_ST_DONE)) { }
    check("accelerator dot product -3 * 5 = -15", (int32_t)ACC_RESULT == -15);
    ACC_STATUS = ACC_ST_DONE;
    ACC_CTRL = ACC_CTRL_START | ACC_CTRL_RELU;
    while (!(ACC_STATUS & ACC_ST_DONE)) { }
    check("accelerator ReLU clamps -15 to 0", ACC_RESULT == 0);
    ACC_STATUS = ACC_ST_DONE;
    ACC_CTRL = ACC_CTRL_START | ACC_CTRL_FIR | ACC_CTRL_RELU;
    while (!(ACC_STATUS & ACC_ST_DONE)) { }
    check("accelerator FIR ReLU clamps -15 to 0", (ACC_YBUF(0) & 0xFFFF) == 0);
    ACC_STATUS = ACC_ST_DONE;
    ACC_CTRL = 0;

    // ---- accelerator configuration registers
    for (uint32_t a = 0x008; a <= 0x010; a += 4) reg_sweep((volatile uint32_t *)(ACC_BASE + a), 0);

    printf("%s: %d failure(s)\n", failures ? "TOGGLE TEST FAILED" : "TOGGLE TEST PASSED", failures);
    return failures;
}
