// main.c — OnionSoC v1 bare-metal demo
//   1. UART console banner + CSR identification
//   2. MAC accelerator vs. the same maths in software (FIR + dot product),
//      bit-exact comparison and speed-up in cycles
//   3. Interrupts: machine timer (MTIP), accelerator-done via the interrupt
//      controller (MEIP), software interrupt (MSIP)
//   4. SPI loop-back and GPIO loop-back (board model in the testbench)
// Returns 0 (→ sim EXIT PASS) only if every check passes.
#include <stdint.h>
#include "soc.h"
#include "lib.h"

#define N_X   256
#define TAPS  16
#define N_Y   (N_X - TAPS + 1)
#define SHIFT 15

static int16_t xs[N_X], ws[N_X];
static int16_t y_sw[N_Y];
static volatile uint32_t timer_ticks, acc_irqs, soft_irqs;
static int failures;

static void check(const char *what, int ok) {
    printf("  [%s] %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok) failures++;
}

static inline void csr_set_mie(uint32_t bits) { __asm__ volatile("csrs mie, %0" :: "r"(bits)); }
static inline void irq_enable(void) { __asm__ volatile("csrsi mstatus, 8"); }
static inline void irq_disable(void) { __asm__ volatile("csrci mstatus, 8"); }

static void timer_arm(uint32_t delta) {
    uint32_t now = TIMER_LO;
    TIMER_CMP_HI = 0xFFFFFFFFu;
    TIMER_CMP_LO = now + delta;
    TIMER_CMP_HI = TIMER_HI;
}

void trap_handler(uint32_t mcause, uint32_t mepc) {
    if ((int32_t)mcause < 0) {
        uint32_t code = mcause & 0x1F;
        if (code == 7) {                       // machine timer
            timer_ticks++;
            if (timer_ticks < 3) timer_arm(2000);
            else TIMER_CMP_HI = 0xFFFFFFFFu;   // stop
        } else if (code == 11) {               // external, via interrupt controller
            uint32_t id = INTC_CLAIM;
            if (id == IRQ_SRC_ACC) { acc_irqs++; ACC_STATUS = ACC_ST_DONE; }
        } else if (code == 3) {                // software
            soft_irqs++;
            TIMER_MSIP = 0;
        }
        return;
    }
    printf("unexpected exception mcause=%u mepc=%08x\n", mcause, mepc);
    sim_exit(99);
}

// Same maths as the accelerator (docs/modules/accel.md): exact sum, round half up, saturate.
static int32_t sat16(int64_t v) { return v > 32767 ? 32767 : v < -32768 ? -32768 : (int32_t)v; }
static void fir_sw(void) {
    for (int n = 0; n < N_Y; n++) {
        int64_t acc = 0;
        for (int k = 0; k < TAPS; k++) acc += (int32_t)ws[k] * xs[n + k];
        y_sw[n] = (int16_t)sat16((acc + (1 << (SHIFT - 1))) >> SHIFT);
    }
}
static int32_t dot_sw(int n) {
    int64_t acc = 0;
    for (int i = 0; i < n; i++) acc += (int32_t)xs[i] * ws[i];
    int64_t r = (acc + (1 << (SHIFT - 1))) >> SHIFT;
    return r > 2147483647LL ? 2147483647 : r < -2147483648LL ? (int32_t)0x80000000 : (int32_t)r;
}

int main(void) {
    uart_init(UART_DIV);
    uint32_t misa, mimpid;
    __asm__ volatile("csrr %0, misa" : "=r"(misa));
    __asm__ volatile("csrr %0, mimpid" : "=r"(mimpid));
    printf("\n=== OnionSoC v1 demo ===\nmisa=%08x (RV32%s%s%s) mimpid=%u\n", misa,
           (misa >> 8) & 1 ? "I" : "", (misa >> 12) & 1 ? "M" : "", (misa >> 20) & 1 ? "U" : "", mimpid);
    check("misa reports RV32IM (v2.2: + U-mode)", (misa & 0xC3FFFFFFu) == 0x40101100u);

    // ---- test signal: square wave + noise, low-pass FIR (Q1.15 coefficients)
    uint32_t lfsr = 0xACE1u;
    for (int i = 0; i < N_X; i++) {
        lfsr = (lfsr >> 1) ^ (-(lfsr & 1u) & 0xB400u);
        xs[i] = (int16_t)(((i / 16) & 1 ? 12000 : -12000) + (int16_t)(lfsr & 0x0FFF) - 2048);
    }
    for (int k = 0; k < N_X; k++) ws[k] = 0;
    for (int k = 0; k < TAPS; k++) ws[k] = (int16_t)(32768 / TAPS);  // moving average

    printf("\n-- MAC accelerator: %d-tap FIR over %d samples --\n", TAPS, N_X);
    uint32_t c0 = read_mcycle();
    fir_sw();
    uint32_t c_sw = read_mcycle() - c0;

    c0 = read_mcycle();
    for (int i = 0; i < N_X; i++) ACC_XBUF(i) = (uint16_t)xs[i];
    for (int k = 0; k < TAPS; k++) ACC_WBUF(k) = (uint16_t)ws[k];
    ACC_LEN = N_Y; ACC_TAPS = TAPS; ACC_SHIFT = SHIFT;
    ACC_CTRL = ACC_CTRL_START | ACC_CTRL_FIR;
    while (!(ACC_STATUS & ACC_ST_DONE)) { }
    int ok = 1;
    for (int n = 0; n < N_Y; n++) if ((int16_t)ACC_YBUF(n) != y_sw[n]) ok = 0;
    uint32_t c_hw = read_mcycle() - c0;
    uint32_t c_eng = ACC_CYCLES;
    ACC_STATUS = ACC_ST_DONE;
    printf("  software : %u cycles\n  accel    : %u cycles total (engine %u, rest = bus copies)\n", c_sw, c_hw, c_eng);
    printf("  speed-up : %u.%02ux end-to-end, %ux engine-only\n", c_sw / c_hw, (c_sw % c_hw) * 100 / c_hw, c_sw / c_eng);
    printf("  y[0..3]  : %d %d %d %d\n", y_sw[0], y_sw[1], y_sw[2], y_sw[3]);
    check("FIR output bit-exact vs software", ok);

    printf("\n-- dot product, 256 pairs --\n");
    for (int k = 0; k < N_X; k++) { ws[k] = (int16_t)(k * 97 - 12000); ACC_WBUF(k) = (uint16_t)ws[k]; }
    c0 = read_mcycle();
    int32_t d_sw = dot_sw(N_X);
    c_sw = read_mcycle() - c0;
    ACC_LEN = N_X; ACC_SHIFT = SHIFT;
    ACC_CTRL = ACC_CTRL_START;
    while (!(ACC_STATUS & ACC_ST_DONE)) { }
    int32_t d_hw = (int32_t)ACC_RESULT;
    printf("  sw=%d (%u cycles) hw=%d (engine %u cycles)\n", d_sw, c_sw, d_hw, ACC_CYCLES);
    check("dot product matches", d_sw == d_hw);
    ACC_STATUS = ACC_ST_DONE;

    printf("\n-- interrupts --\n");
    csr_set_mie((1u << 7) | (1u << 11) | (1u << 3));
    INTC_ENABLE = 1u << IRQ_SRC_ACC;
    irq_enable();
    timer_arm(2000);
    while (timer_ticks < 3) __asm__ volatile("wfi");
    check("3 machine-timer interrupts", timer_ticks == 3);
    ACC_LEN = 64;
    ACC_CTRL = ACC_CTRL_START | ACC_CTRL_IRQ;
    for (int spin = 0; spin < 10000 && !acc_irqs; spin++) { }
    check("accelerator-done external interrupt", acc_irqs == 1);
    TIMER_MSIP = 1;
    for (int spin = 0; spin < 100 && !soft_irqs; spin++) { }
    check("software interrupt", soft_irqs == 1);
    irq_disable();

    // v2: WFI stops the core clock (mcycle stops) until an enabled interrupt is
    // pending; MIE = 0 here, so the core wakes and continues without a trap.
    printf("\n-- WFI sleep: core clock gated until the timer fires --\n");
    {
        uint32_t m0, m1, c0, c1;
        csr_set_mie(1u << 7);
        timer_arm(3000);
        m0 = TIMER_LO;
        __asm__ volatile("csrr %0, mcycle" : "=r"(c0));
        __asm__ volatile("wfi");
        __asm__ volatile("csrr %0, mcycle" : "=r"(c1));
        m1 = TIMER_LO;
        TIMER_CMP_HI = 0xFFFFFFFFu;
        printf("  mtime +%u, mcycle +%u\n", m1 - m0, c1 - c0);
        check("WFI waited for the timer", (m1 - m0) >= 2900);
        /* v2.2: also true on the FPGA build, where sleep is a pipeline stall that holds mcycle */
        check("core clock stopped while asleep (mcycle << mtime)", (c1 - c0) < 200);
    }

    printf("\n-- SPI loop-back (MOSI->MISO), mode 0 --\n");
    SPI_CLKDIV = 2; SPI_CTRL = 0; SPI_CS = 0;
    ok = 1;
    for (int i = 0; i < 8; i++) {
        uint8_t b = (uint8_t)(0x3C + 37 * i);
        SPI_DATA = b;
        while (!(SPI_STATUS & 2)) { }
        if ((SPI_DATA & 0xFF) != b) ok = 0;
    }
    SPI_CS = 1;
    check("8 bytes echoed", ok);

    printf("\n-- GPIO loop-back (board rotates outputs by 8) --\n");
    GPIO_OE = 0xFFFFFFFFu;
    GPIO_OUT = 0x00C0FFEEu;
    for (int i = 0; i < 4; i++) __asm__ volatile("nop");
    uint32_t in = GPIO_IN;
    printf("  out=%08x in=%08x\n", GPIO_OUT, in);
    check("GPIO input = rotl(out, 8)", (in & ~1u) == (((0x00C0FFEEu << 8) | (0x00C0FFEEu >> 24)) & ~1u));

    // LED chaser on GPIO[7:0]: something to watch in the console (+leds) and the waveform.
    // Wait for the UART to drain first so the testbench's LED lines don't interleave with text.
    printf("\n-- GPIO LED chaser on gpio_o[7:0] (shown by the testbench with +leds) --\n");
    while ((UART_STATUS & (UART_ST_TXEMPTY | UART_ST_TXBUSY)) != UART_ST_TXEMPTY) { }
    for (int i = 0; i < 15; i++) {
        int pos = i < 8 ? i : 14 - i;              // 0..7..0
        GPIO_OUT = 1u << pos;
        for (volatile int d = 0; d < 40; d++) { }  // ~ 400 cycles per step
    }
    GPIO_OUT = 0;

    printf("\n%s: %d failure(s)\n", failures ? "DEMO FAILED" : "DEMO PASSED", failures);
    return failures;
}
