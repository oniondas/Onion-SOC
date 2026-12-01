// fir.c — real-time FIR filter on the MAC accelerator, played out on the SPI DAC
//
// Signal chain (all on the chip, fs = 20 kHz of chip time):
//   sine/square generator + LFSR noise --> x[n] --> 31-tap low-pass FIR (fc = 1 kHz) --> y[n]
//   A timer interrupt every 1/fs writes x[n] to DAC channel A and y[n] to channel B over SPI,
//   so the scope shows the noisy input and the filtered output as analog voltages.
// Blocks of 64 samples are double-buffered: main() filters block k+1 while the interrupt plays block k.
//
//   SW0  0 = FIR on the MAC accelerator, 1 = same FIR in software (RV32IM MUL)
//   SW2..SW1  tone: 200 / 400 / 800 / 2000 Hz (2 kHz is above the cut-off and gets attenuated)
//   SW3  1 = noise off
//   SW4  1 = square wave instead of sine
//   SW5  1 = ReLU on the output (negative half clipped)
//   LEDs  bar graph of the output level;  HEX1:0  CPU load of the filter in %
//   UART  status every 32 blocks: compute cycles per block (accelerator vs software) and underruns
#include "board.h"
#include "tables.h"

#define FS      20000u
#define TS      (F_CPU / FS)          // chip clocks per sample
#define B       64                    // samples per block
#define NX      (B + FIR_TAPS - 1)
#define SHIFT   15

static int16_t xin[NX];               // [0..T-2] history, [T-1..] new samples
static int16_t play_x[2][B], play_y[2][B];
static volatile uint32_t ready[2] = {1, 0};
static volatile uint32_t cur, idx, underruns;
static uint32_t deadline;

// ---------------------------------------------------------------- sample-clock interrupt
static inline uint32_t to_code(int32_t v) {
    int32_t c = (v >> 4) + 2048;
    return c < 0 ? 0 : c > 4095 ? 4095 : (uint32_t)c;
}
void trap_handler(uint32_t mcause, uint32_t mepc) {
    if ((int32_t)mcause < 0 && (mcause & 0x1F) == 7) {
        deadline += TS;
        timer_arm_at(deadline);
        dac_write(0, to_code(play_x[cur][idx]));
        dac_write(1, to_code(play_y[cur][idx]));
        if (++idx == B) {
            idx = 0;
            uint32_t nxt = cur ^ 1;
            if (ready[nxt]) { ready[cur] = 0; cur = nxt; }
            else underruns++;             // next block not ready: replay this one
        }
        return;
    }
    printf("\nunexpected trap mcause=%x mepc=%x\n", mcause, mepc);
    for (;;) { }
}

// ---------------------------------------------------------------- non-blocking UART log
static char txr[512];
static uint32_t txh, txt;
static void q_putc(char c) { if (((txh + 1) & 511) != txt) { txr[txh] = c; txh = (txh + 1) & 511; } }
static void q_str(const char *s) { while (*s) q_putc(*s++); }
static void q_dec(uint32_t v, int w) {
    char b[11]; int n = 0;
    do { b[n++] = '0' + v % 10; v /= 10; } while (v);
    while (n < w) b[n++] = ' ';
    while (n) q_putc(b[--n]);
}
static void tx_pump(void) {
    while (txt != txh && !(UART_STATUS & UART_ST_TXFULL)) { UART_TXDATA = (uint8_t)txr[txt]; txt = (txt + 1) & 511; }
}

// ---------------------------------------------------------------- the filter, two ways
static int16_t y_tmp[B];
static int32_t sat16(int64_t v) { return v > 32767 ? 32767 : v < -32768 ? -32768 : (int32_t)v; }
static void fir_sw(int relu) {
    for (int n = 0; n < B; n++) {
        int32_t acc = 0;                  // 31 x Q15*Q15 fits in 40 bits; use 64 to be exact
        int64_t a64 = 0;
        for (int k = 0; k < FIR_TAPS; k++) a64 += (int32_t)FIR_H[k] * xin[n + k];
        acc = sat16((a64 + (1 << (SHIFT - 1))) >> SHIFT);
        if (relu && acc < 0) acc = 0;
        y_tmp[n] = (int16_t)acc;
    }
}
static void fir_acc(int relu) {
    for (int i = 0; i < NX; i++) ACC_XBUF(i) = (uint16_t)xin[i];
    ACC_LEN = B; ACC_TAPS = FIR_TAPS; ACC_SHIFT = SHIFT;
    ACC_CTRL = ACC_CTRL_START | ACC_CTRL_FIR | (relu ? ACC_CTRL_RELU : 0);
    while (!(ACC_STATUS & ACC_ST_DONE)) { }
    for (int n = 0; n < B; n++) y_tmp[n] = (int16_t)ACC_YBUF(n);
    ACC_STATUS = ACC_ST_DONE;
}

// ---------------------------------------------------------------- signal generator
static uint32_t phase, lfsr = 0xACE1u;
static void gen_block(uint32_t sw) {
    static const uint32_t tone[4] = {200, 400, 800, 2000};
    uint32_t inc = (uint32_t)(((uint64_t)tone[(sw >> 1) & 3] << 32) / FS);
    for (int i = FIR_TAPS - 1; i < NX; i++) {
        int32_t s = (sw & 0x10) ? ((phase & 0x80000000u) ? -32767 : 32767) : SINE256[phase >> 24];
        phase += inc;
        s >>= 1;                                           // 0.5 full scale
        lfsr = (lfsr >> 1) ^ (-(lfsr & 1u) & 0xB400u);     // 16-bit Galois LFSR
        if (!(sw & 0x08)) s += ((int32_t)(lfsr & 0xFFFF) - 32768) >> 2;   // +-0.25 noise
        xin[i] = (int16_t)s;
    }
}

int main(void) {
    uart_init(BAUDDIV);
    GPIO_OE = LED_MASK | HEX_MASK;
    dac_init();
    printf("\n== OnionSoC real-time FIR: MAC accelerator -> SPI DAC ==\n");
    printf("fs=20 kHz, %u taps, block %u samples, clock %u MHz (%u clocks/sample)\n",
           FIR_TAPS, B, F_CPU / 1000000u, TS);
    for (int k = 0; k < FIR_TAPS; k++) ACC_WBUF(k) = (uint16_t)FIR_H[k];

    // bit-exact check of the accelerator against the software filter on one block
    gen_block(0);
    uint32_t c0 = read_mcycle(); fir_sw(0); uint32_t c_sw = read_mcycle() - c0;
    int16_t ref[B]; for (int n = 0; n < B; n++) ref[n] = y_tmp[n];
    c0 = read_mcycle(); fir_acc(0); uint32_t c_acc = read_mcycle() - c0;
    int same = 1; for (int n = 0; n < B; n++) if (ref[n] != y_tmp[n]) same = 0;
    printf("self-check: accelerator %s software on 64 outputs; %u vs %u cycles per block (%u.%ux)\n\n",
           same ? "==" : "!=", c_acc, c_sw, c_sw / c_acc, (c_sw * 10 / c_acc) % 10);

    deadline = mtime_lo() + TS;
    timer_arm_at(deadline);
    csr_set_mie(MIE_MTIE);
    irq_on();

    uint32_t wr = 1, blocks = 0, worst = 0, sum = 0;
    for (;;) {
        while (ready[wr]) tx_pump();                      // wait until that buffer is free
        uint32_t sw = SW(gpio_in());
        uint32_t t0 = read_mcycle();
        gen_block(sw);
        if (sw & 1) fir_sw(sw & 0x20); else fir_acc(sw & 0x20);
        uint32_t dt = read_mcycle() - t0;
        int32_t peak = 0;
        for (int n = 0; n < B; n++) {
            play_x[wr][n] = xin[FIR_TAPS - 1 + n];
            play_y[wr][n] = y_tmp[n];
            int32_t a = y_tmp[n] < 0 ? -y_tmp[n] : y_tmp[n];
            if (a > peak) peak = a;
        }
        for (int i = 0; i < FIR_TAPS - 1; i++) xin[i] = xin[B + i];   // keep history
        ready[wr] = 1;
        wr ^= 1;
        uint32_t load = dt * 100u / (B * TS);
        leds((1u << ((peak * 8) >> 14 > 8 ? 8 : (peak * 8) >> 14)) - 1);
        hex2(((load / 10) << 4) | (load % 10));
        if (dt > worst) worst = dt;
        sum += dt;
        if (++blocks % 32 == 0) {
            q_str(sw & 1 ? "[software] " : "[accel]    ");
            q_str("filter "); q_dec(sum / 32, 6); q_str(" cyc/block (worst "); q_dec(worst, 6);
            q_str("), CPU load "); q_dec(sum / 32 * 100u / (B * TS), 2); q_str("%, underruns ");
            q_dec(underruns, 1); q_str("\n");
            worst = 0; sum = 0;
        }
    }
}
