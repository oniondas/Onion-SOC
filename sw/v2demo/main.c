// main.c — OnionSoC v2 peripherals system test (runs on the full SoC model)
//   1. Watchdog: TIMEOUT reset, then BADKEY reset; the cause register survives
//      each reset, and is used as the test's own state across reboots
//   2. I2C: 24C02-style EEPROM in the testbench (address 0x50): page write,
//      pointer set + repeated START + sequential read, NACK from an absent address
//   3. PWM: 20 periods of 30 % duty with complementary output and 3-clock dead
//      time on channel 0 (the testbench measures the pins)
//   4. DMA: SRAM→SRAM copy vs. CPU memcpy; CPU asleep (WFI) while the DMA works;
//      FIR on the MAC accelerator fed and drained by DMA vs. CPU copies (v1 way);
//      bus error on an unmapped address
// Returns 0 (sim EXIT PASS) only if every check passes.
#include <stdint.h>
#include "soc.h"
#include "lib.h"

#define N_X   256
#define TAPS  16
#define N_Y   (N_X - TAPS + 1)
#define SHIFT 15
#define NCOPY 512          /* src + dst = 4 KB: both fit the D-cache, best case for the CPU */

static int16_t xs[N_X], ws[TAPS];
static int16_t y_sw[N_Y], y_cpu[N_Y], y_dma[N_Y];
// one array so src and the CPU destination are adjacent (2 KB apart): they do not
// conflict in the 4 KB direct-mapped D-cache, i.e. the CPU copy runs all hits
static uint32_t bufs[3][NCOPY] __attribute__((aligned(4096)));
#define src_buf bufs[0]
#define dst_cpu ((volatile uint32_t *)bufs[1])   /* volatile: keep the copy loop */
#define dst_dma bufs[2]
static volatile uint32_t dma_irqs;
static int failures;

static void check(const char *what, int ok) {
    printf("  [%s] %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok) failures++;
}
static inline void fence_i(void) { __asm__ volatile("fence.i" ::: "memory"); }
static inline void csr_set_mie(uint32_t bits) { __asm__ volatile("csrs mie, %0" :: "r"(bits)); }
static void uart_drain(void) {
    while ((UART_STATUS & (UART_ST_TXEMPTY | UART_ST_TXBUSY)) != UART_ST_TXEMPTY) { }
}

void trap_handler(uint32_t mcause, uint32_t mepc) {
    if ((int32_t)mcause < 0 && (mcause & 0x1F) == 11) {
        uint32_t id = INTC_CLAIM;
        if (id == IRQ_SRC_DMA) {
            dma_irqs++;
            DMA_STATUS(0) = DMA_ST_DONE | DMA_ST_ERR;
            DMA_STATUS(1) = DMA_ST_DONE | DMA_ST_ERR;
        }
        return;
    }
    printf("unexpected trap mcause=%x mepc=%08x\n", mcause, mepc);
    sim_exit(99);
}

// ------------------------------------------------------------------ I2C
static uint32_t i2c(uint32_t cmd, uint32_t data) {
    if (cmd & I2C_CMD_WR) I2C_TXDATA = data;
    I2C_CMD = cmd;
    while (I2C_STATUS & I2C_ST_BUSY) { }
    uint32_t st = I2C_STATUS;
    I2C_STATUS = I2C_ST_DONE;
    return st;
}

// ------------------------------------------------------------------ DMA
static void dma_go(int ch, const void *src, void *dst, uint32_t n, uint32_t mode) {
    DMA_SRC(ch) = (uint32_t)src;
    DMA_DST(ch) = (uint32_t)dst;
    DMA_COUNT(ch) = n;
    DMA_CTRL(ch) = DMA_START | mode;
}
static void dma_wait(int ch) { while (DMA_STATUS(ch) & DMA_ST_BUSY) { } }

static int32_t sat16(int64_t v) { return v > 32767 ? 32767 : v < -32768 ? -32768 : (int32_t)v; }

// Watchdog timeout for test 1. 20 000 cycles suits the simulator's fast UART; on the
// FPGA board (38 400 baud) the "armed" line takes ~350 000 cycles to send, so the
// board build passes -DWDT_CYCLES=2000000 (fpga/arty/README.md).
#ifndef WDT_CYCLES
#define WDT_CYCLES 20000
#endif

int main(void) {
    uart_init(UART_DIV);
    uint32_t cause = (WDT_STATUS >> 1) & 3;

    // ---------------------------------------------------------------- 1. watchdog
    if (cause == 0) {
        printf("\n=== OnionSoC v2 peripherals ===\n\n-- watchdog: hang with the dog armed --\n");
        uart_drain();                              // on a real UART the text takes ms to leave
        WDT_LOAD = WDT_CYCLES;
        WDT_CTRL = 1u | (1u << 2);                 // EN | LOCK
        WDT_CTRL = 0;                              // locked: must be ignored
        printf("  armed+locked, CTRL=%x; now hanging...\n", WDT_CTRL);
        uart_drain();
        for (;;) { }
    }
    if (cause == 1) {
        printf("\n  rebooted, CAUSE=%u\n", cause);
        check("watchdog TIMEOUT reset, cause survived the reset", 1);
        WDT_STATUS = 0x10;
        printf("\n-- watchdog: wild write to KICK --\n");
        WDT_LOAD = 1000000;
        WDT_CTRL = 1u;
        uart_drain();
        WDT_KICK = 0x12345678u;                    // wrong key: immediate reset
        for (;;) { }
    }
    printf("\n  rebooted, CAUSE=%u\n", cause);
    check("watchdog BADKEY reset, cause survived the reset", cause == 3);
    WDT_STATUS = 0x10;

    // ---------------------------------------------------------------- 2. I2C
    printf("\n-- I2C: 24C02 EEPROM at 0x50 --\n");
    I2C_PRESCALE = 4;                              // T_SCL = 4*5+3 = 23 clocks
    I2C_CTRL = 1;
    static const uint8_t msg[8] = {0xDE, 0xAD, 0xBE, 0xEF, 0x01, 0x23, 0x45, 0x67};
    int ok = !(i2c(I2C_CMD_STA | I2C_CMD_WR, 0x50 << 1) & I2C_ST_RXACK);
    ok &= !(i2c(I2C_CMD_WR, 0x20) & I2C_ST_RXACK);
    for (int i = 0; i < 8; i++)
        ok &= !(i2c(I2C_CMD_WR | (i == 7 ? I2C_CMD_STO : 0), msg[i]) & I2C_ST_RXACK);
    check("page write of 8 bytes ACKed", ok);
    uint32_t c0 = read_mcycle();
    i2c(I2C_CMD_STA | I2C_CMD_WR, 0x50 << 1);
    i2c(I2C_CMD_WR, 0x20);
    i2c(I2C_CMD_STA | I2C_CMD_WR, 0x50 << 1 | 1);  // repeated START, read
    ok = 1;
    for (int i = 0; i < 8; i++) {
        i2c(I2C_CMD_RD | (i == 7 ? I2C_CMD_NACK | I2C_CMD_STO : 0), 0);
        ok &= I2C_RXDATA == msg[i];
    }
    uint32_t c_rd = read_mcycle() - c0;
    printf("  random read of 8 bytes: %u cycles (%u SCL periods of 23)\n", c_rd, c_rd / 23);
    check("read back equals written bytes", ok);
    check("absent address 0x23 is NACKed",
          i2c(I2C_CMD_STA | I2C_CMD_WR | I2C_CMD_STO, 0x23 << 1) & I2C_ST_RXACK);
    check("bus idle after STOP", !(I2C_STATUS & (1u << 4)));

    // ---------------------------------------------------------------- 3. PWM
    printf("\n-- PWM: ch0 30 %% duty, complementary, dead time 3 --\n");
    PWM_TOP = 99;
    PWM_CMP(0) = 30;
    PWM_DEADTIME = 3;
    PWM_CHCTRL = 0x5;                              // ch0 EN | COMP_EN
    PWM_STATUS = 1;
    PWM_CTRL = 1;
    for (int p = 0; p < 20; p++) {
        while (!(PWM_STATUS & 1)) { }
        PWM_STATUS = 1;
    }
    PWM_CTRL = 0;
    PWM_CHCTRL = 0;                                // both pins inactive
    printf("  PWM periods=20 top=99 cmp=30 dt=3 (pins measured by the testbench)\n");
    check("PWM ran 20 periods", 1);

    // ---------------------------------------------------------------- 4. DMA
    printf("\n-- DMA: SRAM to SRAM copy, %d words --\n", NCOPY);
    for (int i = 0; i < NCOPY; i++) src_buf[i] = i * 0x9E3779B9u;
    for (int i = 0; i < NCOPY; i++) dst_cpu[i] = 0;      // warm both buffers in the D-cache
    c0 = read_mcycle();
    for (int i = 0; i < NCOPY; i += 4) {                 // unrolled word copy, all hits
        uint32_t a = src_buf[i], b = src_buf[i + 1], c = src_buf[i + 2], d = src_buf[i + 3];
        dst_cpu[i] = a; dst_cpu[i + 1] = b; dst_cpu[i + 2] = c; dst_cpu[i + 3] = d;
    }
    uint32_t c_cpu = read_mcycle() - c0;
    ok = 1;
    for (int i = 0; i < NCOPY; i++) ok &= dst_cpu[i] == src_buf[i];
    check("CPU copy correct", ok);
    c0 = read_mcycle();
    fence_i();                                     // write back src (DMA bypasses the cache)
    uint32_t c_fl = read_mcycle() - c0;
    c0 = read_mcycle();
    dma_go(0, src_buf, dst_dma, NCOPY, DMA_SSIZE(2) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC);
    dma_wait(0);
    uint32_t c_dma = read_mcycle() - c0;
    c0 = read_mcycle();
    fence_i();                                     // drop stale lines of dst
    c_fl += read_mcycle() - c0;
    ok = 1;
    for (int i = 0; i < NCOPY; i++) ok &= dst_dma[i] == src_buf[i];
    printf("  CPU word copy (cache-hot, unrolled): %u cycles; DMA: %u cycles + %u for 2 cache flushes\n",
           c_cpu, c_dma, c_fl);
    check("DMA copy correct", ok);
    DMA_STATUS(0) = DMA_ST_DONE;

    printf("\n-- DMA with the CPU asleep (WFI until the DMA-done interrupt) --\n");
    for (int i = 0; i < NCOPY; i++) dst_dma[i] = 0;
    fence_i();
    csr_set_mie(1u << 11);
    INTC_ENABLE = 1u << IRQ_SRC_DMA;
    __asm__ volatile("csrsi mstatus, 8");
    uint32_t m0 = TIMER_LO, k0 = read_mcycle();
    dma_go(1, src_buf, dst_dma, NCOPY, DMA_SSIZE(2) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC | DMA_IRQ);
    while (!dma_irqs) __asm__ volatile("wfi");
    uint32_t m1 = TIMER_LO, k1 = read_mcycle();
    __asm__ volatile("csrci mstatus, 8");
    fence_i();
    ok = 1;
    for (int i = 0; i < NCOPY; i++) ok &= dst_dma[i] == src_buf[i];
    printf("  elapsed %u cycles (mtime), core clocked %u of them\n", m1 - m0, k1 - k0);
    check("DMA-done interrupt woke the core, copy correct", ok && dma_irqs == 1);
#ifndef ONION_NO_CG
    check("core clock gated during the transfer", (k1 - k0) * 4 < (m1 - m0));
#endif

    printf("\n-- FIR %d taps x %d samples: accelerator fed by CPU vs. DMA --\n", TAPS, N_X);
    uint32_t lfsr = 0xACE1u;
    for (int i = 0; i < N_X; i++) {
        lfsr = (lfsr >> 1) ^ (-(lfsr & 1u) & 0xB400u);
        xs[i] = (int16_t)(((i / 16) & 1 ? 12000 : -12000) + (int16_t)(lfsr & 0x0FFF) - 2048);
    }
    for (int k = 0; k < TAPS; k++) ws[k] = (int16_t)(32768 / TAPS - 37 * k);
    c0 = read_mcycle();
    for (int n = 0; n < N_Y; n++) {
        int64_t acc = 0;
        for (int k = 0; k < TAPS; k++) acc += (int32_t)ws[k] * xs[n + k];
        y_sw[n] = (int16_t)sat16((acc + (1 << (SHIFT - 1))) >> SHIFT);
    }
    uint32_t c_sw = read_mcycle() - c0;

    // v1 way: CPU copies operands in and results out
    c0 = read_mcycle();
    for (int i = 0; i < N_X; i++) ACC_XBUF(i) = (uint16_t)xs[i];
    for (int k = 0; k < TAPS; k++) ACC_WBUF(k) = (uint16_t)ws[k];
    ACC_LEN = N_Y; ACC_TAPS = TAPS; ACC_SHIFT = SHIFT;
    ACC_CTRL = ACC_CTRL_START | ACC_CTRL_FIR;
    while (!(ACC_STATUS & ACC_ST_DONE)) { }
    for (int n = 0; n < N_Y; n++) y_cpu[n] = (int16_t)ACC_YBUF(n);
    uint32_t c_cpucopy = read_mcycle() - c0;
    ACC_STATUS = ACC_ST_DONE;

    // v2 way: DMA in (two channels at once), DMA out, int16 <-> word conversion in the DMA
    c0 = read_mcycle();
    fence_i();
    uint32_t t1 = read_mcycle();
    dma_go(0, xs, (void *)(ACC_BASE + 0x800), N_X, DMA_SSIZE(1) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC | DMA_SEXT);
    dma_go(1, ws, (void *)(ACC_BASE + 0x400), TAPS, DMA_SSIZE(1) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC | DMA_SEXT);
    ACC_LEN = N_Y; ACC_TAPS = TAPS; ACC_SHIFT = SHIFT;
    dma_wait(0); dma_wait(1);
    uint32_t t2 = read_mcycle();
    ACC_CTRL = ACC_CTRL_START | ACC_CTRL_FIR;
    while (!(ACC_STATUS & ACC_ST_DONE)) { }
    uint32_t t3 = read_mcycle();
    dma_go(0, (void *)(ACC_BASE + 0xC00), y_dma, N_Y, DMA_SSIZE(2) | DMA_DSIZE(1) | DMA_SINC | DMA_DINC);
    dma_wait(0);
    uint32_t t4 = read_mcycle();
    fence_i();
    uint32_t c_dmafir = read_mcycle() - c0;
    printf("  phases: flush %u, dma in %u, engine %u, dma out %u, flush %u\n", t1 - c0, t2 - t1, t3 - t2, t4 - t3, c0 + c_dmafir - t4);
    uint32_t c_eng = ACC_CYCLES;
    ACC_STATUS = ACC_ST_DONE;
    DMA_STATUS(0) = DMA_ST_DONE; DMA_STATUS(1) = DMA_ST_DONE;
    int ok_cpu = 1, ok_dma = 1;
    for (int n = 0; n < N_Y; n++) { ok_cpu &= y_cpu[n] == y_sw[n]; ok_dma &= y_dma[n] == y_sw[n]; }
    printf("  software           : %u cycles\n", c_sw);
    printf("  accel, CPU copies  : %u cycles (%u.%02ux)\n", c_cpucopy, c_sw / c_cpucopy,
           (c_sw % c_cpucopy) * 100 / c_cpucopy);
    printf("  accel, DMA copies  : %u cycles (%u.%02ux), engine %u\n", c_dmafir, c_sw / c_dmafir,
           (c_sw % c_dmafir) * 100 / c_dmafir, c_eng);
    printf("  FIR speed-up: %u.%02ux end-to-end with DMA\n", c_sw / c_dmafir, (c_sw % c_dmafir) * 100 / c_dmafir);
    check("CPU-copy FIR bit-exact", ok_cpu);
    check("DMA-fed FIR bit-exact", ok_dma);

    // v2.1: where the operands live, and how they cross the bus
    //   A  SRAM (cached)  + flush, one int16 per bus word      (= the run above)
    //   B  SRAM (cached)  + flush, PACK: two int16 per word
    //   C  scratchpad (uncached), one int16 per word: no cache maintenance
    //   D  scratchpad (uncached), PACK
    // The CPU writes the samples just before the timer starts, as for the software
    // baseline (which reads them from cached SRAM): in A/B they are then dirty in
    // the D-cache, so the flush must write them back.
    printf("\n-- FIR via DMA: operand placement x bus format (v2.1) --\n");
    int16_t *xs_spm = (int16_t *)SPM_BASE, *ws_spm = (int16_t *)(SPM_BASE + 0x200);
    int16_t *y_spm = (int16_t *)(SPM_BASE + 0x400);
    for (int i = 0; i < N_X; i++) xs_spm[i] = xs[i];
    for (int k = 0; k < TAPS; k++) ws_spm[k] = ws[k];
    static const char *vname[4] = {"A SRAM+flush, 1/word", "B SRAM+flush, packed", "C scratchpad, 1/word", "D scratchpad, packed"};
    uint32_t best = 0;
    for (int v = 0; v < 4; v++) {
        int spm = v >= 2, pk = v & 1;
        const int16_t *xsrc = spm ? xs_spm : xs, *wsrc = spm ? ws_spm : ws;
        int16_t *ydst = spm ? y_spm : y_dma;
        for (int n = 0; n < N_Y; n++) ydst[n] = 0;
        if (!spm) fence_i();                         // y_dma zeroed through the cache: write it back
        uint32_t pc = pk ? ACC_CTRL_PACK : 0;
        ACC_CTRL = pc | ACC_CTRL_FIR;                // PACK selects the bus view of the buffers
        // the producer has just written the samples (untimed, as for software):
        // in SRAM they are now dirty in the D-cache, in the scratchpad they are not cached
        if (spm) { for (int i = 0; i < N_X; i++) xs_spm[i] = xs[i]; for (int k = 0; k < TAPS; k++) ws_spm[k] = ws[k]; }
        else     { for (int i = 0; i < N_X; i++) ((volatile int16_t *)xs)[i] = xs[i]; for (int k = 0; k < TAPS; k++) ((volatile int16_t *)ws)[k] = ws[k]; }
        c0 = read_mcycle();
        if (!spm) fence_i();
        uint32_t u1 = read_mcycle();
        if (pk) {
            dma_go(0, xsrc, (void *)(ACC_BASE + 0x800), N_X / 2, DMA_SSIZE(2) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC);
            dma_go(1, wsrc, (void *)(ACC_BASE + 0x400), TAPS / 2, DMA_SSIZE(2) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC);
        } else {
            dma_go(0, xsrc, (void *)(ACC_BASE + 0x800), N_X, DMA_SSIZE(1) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC | DMA_SEXT);
            dma_go(1, wsrc, (void *)(ACC_BASE + 0x400), TAPS, DMA_SSIZE(1) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC | DMA_SEXT);
        }
        ACC_LEN = N_Y; ACC_TAPS = TAPS; ACC_SHIFT = SHIFT;
        dma_wait(0); dma_wait(1);
        uint32_t u2 = read_mcycle();
        ACC_CTRL = pc | ACC_CTRL_START | ACC_CTRL_FIR;
        while (!(ACC_STATUS & ACC_ST_DONE)) { }
        uint32_t u3 = read_mcycle();
        if (pk) dma_go(0, (void *)(ACC_BASE + 0xC00), ydst, N_Y / 2, DMA_SSIZE(2) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC);
        else    dma_go(0, (void *)(ACC_BASE + 0xC00), ydst, N_Y, DMA_SSIZE(2) | DMA_DSIZE(1) | DMA_SINC | DMA_DINC);
        dma_wait(0);
        if (pk && (N_Y & 1)) ydst[N_Y - 1] = (int16_t)(REG32(ACC_BASE + 0xC00 + 2 * (N_Y - 1)) & 0xFFFF);
        uint32_t u4 = read_mcycle();
        if (!spm) fence_i();                         // drop stale cached copies of y_dma
        uint32_t c = read_mcycle() - c0;
        ACC_STATUS = ACC_ST_DONE;
        DMA_STATUS(0) = DMA_ST_DONE; DMA_STATUS(1) = DMA_ST_DONE;
        ACC_CTRL = 0;
        int okv = 1;
        for (int n = 0; n < N_Y; n++) okv &= ydst[n] == y_sw[n];
        printf("  %s: %u cycles = %u.%02ux  (flush %u, in %u, engine %u, out %u, flush %u) %s\n", vname[v], c,
               c_sw / c, (c_sw % c) * 100 / c, u1 - c0, u2 - u1, u3 - u2, u4 - u3, c0 + c - u4, okv ? "bit-exact" : "WRONG");
        check(vname[v], okv);
        if (v == 3) best = c;
    }
    printf("  FIR speed-up v2.1: %u.%02ux end-to-end (scratchpad + packed DMA)\n", c_sw / best, (c_sw % best) * 100 / best);

    printf("\n-- DMA bus error --\n");
    dma_go(0, (void *)0x30000000u, dst_dma, 4, DMA_SSIZE(2) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC);
    dma_wait(0);
    check("read from unmapped address sets ERR", DMA_STATUS(0) == DMA_ST_ERR);
    DMA_STATUS(0) = DMA_ST_ERR;

    printf("\n%s: %d failure(s)\n", failures ? "V2 PERIPHERALS FAILED" : "V2 PERIPHERALS PASSED", failures);
    return failures;
}
