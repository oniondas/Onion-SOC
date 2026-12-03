// main.c — OnionSoC v2.2 packed-SIMD benchmark: plain RV32IM vs. the SIMD
// instructions vs. the MAC accelerator, on the short kernels SIMD is for.
//
//   1. int8 dot product, 64 and 256 elements  (one neuron of a quantised layer)
//   2. Q15 FIR, 16 taps x 256 samples         (the same filter as sw/v2demo)
//   3. int8 fully-connected layer, 64 -> 16, ReLU, requantised to int8
//
// Every SIMD and accelerator result is checked bit-exact against the scalar
// code. Cycle counts are mcycle, data already in the D-cache (each kernel runs
// once to warm it, then once measured). The accelerator is timed end to end:
// filling its buffers with CPU stores, running, reading the result back, since
// that is the cost a program pays. It works on int16, so the int8 kernels are
// sign-extended into it (exact: same products, same sums).
// Returns 0 (sim EXIT PASS) only if every check passes.
#include <stdint.h>
#include "soc.h"
#include "lib.h"
#include "simd.h"

#define NOINLINE __attribute__((noipa))      // no inlining, and no pure-function moves across mcycle reads

static int failures;
static void check(const char *what, int ok) {
    printf("  [%s] %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok) failures++;
}
static void ratio(const char *what, uint32_t base, uint32_t c) {
    printf("    %s: %u cycles, %u.%02ux\n", what, c, base / c, (base % c) * 100 / c);
}

// ------------------------------------------------------------------ data
#define NMAX 256
static int8_t  a8[NMAX] __attribute__((aligned(4))), b8[NMAX] __attribute__((aligned(4)));
#define TAPS  16
#define N_X   256
#define N_Y   (N_X - TAPS + 1)
#define SHIFT 15
static int16_t xs[N_X + 2] __attribute__((aligned(4)));
static int16_t xs1[N_X + 2] __attribute__((aligned(4)));   // xs shifted by one: odd n stays word-aligned
static int16_t ws[TAPS] __attribute__((aligned(4)));
static int16_t y_ref[N_Y], y_simd[N_Y], y_acc[N_Y];
#define NI 64
#define NO 16
static int8_t  win[NO][NI] __attribute__((aligned(4)));
static int8_t  xin[NI] __attribute__((aligned(4)));
static int32_t bias[NO];
static int8_t  out_ref[NO], out_simd[NO];

static uint32_t lfsr = 0xACE1u;
static uint32_t rnd(void) { lfsr = (lfsr >> 1) ^ (-(lfsr & 1u) & 0xB400u); return lfsr; }
static int32_t sat16(int32_t v) { return v > 32767 ? 32767 : v < -32768 ? -32768 : v; }

// ------------------------------------------------------------------ 1. dot
NOINLINE static int32_t dot8_scalar(const int8_t *a, const int8_t *b, int n) {
    int32_t s = 0;
    for (int i = 0; i < n; i++) s += a[i] * b[i];
    return s;
}
NOINLINE static int32_t dot8_simd(const int8_t *a, const int8_t *b, int n) {
    const uint32_t *pa = (const uint32_t *)a, *pb = (const uint32_t *)b;
    uint32_t s0 = 0, s1 = 0, s2 = 0, s3 = 0;
    for (int i = 0; i < n / 4; i += 4) {           // 16 elements per pass, n % 16 == 0
        s0 = pm4adda_b(s0, pa[i], pb[i]);
        s1 = pm4adda_b(s1, pa[i + 1], pb[i + 1]);
        s2 = pm4adda_b(s2, pa[i + 2], pb[i + 2]);
        s3 = pm4adda_b(s3, pa[i + 3], pb[i + 3]);
    }
    return (int32_t)(s0 + s1 + s2 + s3);
}
NOINLINE static int32_t dot_accel(const int8_t *a, const int8_t *b, int n) {
    for (int i = 0; i < n; i++) { ACC_XBUF(i) = (uint16_t)a[i]; ACC_WBUF(i) = (uint16_t)b[i]; }
    ACC_LEN = n; ACC_SHIFT = 0;
    ACC_CTRL = ACC_CTRL_START;
    while (!(ACC_STATUS & ACC_ST_DONE)) { }
    int32_t r = (int32_t)ACC_RESULT;
    ACC_STATUS = ACC_ST_DONE;
    return r;
}

// ------------------------------------------------------------------ 2. FIR
NOINLINE static void fir_scalar(int16_t *y) {
    for (int n = 0; n < N_Y; n++) {
        int32_t acc = 1 << (SHIFT - 1);
        for (int k = 0; k < TAPS; k++) acc += ws[k] * xs[n + k];
        y[n] = (int16_t)sat16(acc >> SHIFT);
    }
}
NOINLINE static void fir_simd(int16_t *y) {
    const uint32_t *w = (const uint32_t *)ws;
    uint32_t w0 = w[0], w1 = w[1], w2 = w[2], w3 = w[3], w4 = w[4], w5 = w[5], w6 = w[6], w7 = w[7];
    for (int n = 0; n < N_Y; n++) {
        // x[n..n+15] as 8 aligned halfword pairs: from xs for even n, from xs1 for odd n
        const uint32_t *x = (const uint32_t *)((n & 1) ? &xs1[n - 1] : &xs[n]);
        uint32_t acc = 1u << (SHIFT - 1);
        acc = pm2adda_h(acc, x[0], w0); acc = pm2adda_h(acc, x[1], w1);
        acc = pm2adda_h(acc, x[2], w2); acc = pm2adda_h(acc, x[3], w3);
        acc = pm2adda_h(acc, x[4], w4); acc = pm2adda_h(acc, x[5], w5);
        acc = pm2adda_h(acc, x[6], w6); acc = pm2adda_h(acc, x[7], w7);
        y[n] = (int16_t)sat16((int32_t)acc >> SHIFT);
    }
}
NOINLINE static void fir_accel(int16_t *y) {
    for (int i = 0; i < N_X; i++) ACC_XBUF(i) = (uint16_t)xs[i];
    for (int k = 0; k < TAPS; k++) ACC_WBUF(k) = (uint16_t)ws[k];
    ACC_LEN = N_Y; ACC_TAPS = TAPS; ACC_SHIFT = SHIFT;
    ACC_CTRL = ACC_CTRL_START | ACC_CTRL_FIR;
    while (!(ACC_STATUS & ACC_ST_DONE)) { }
    for (int n = 0; n < N_Y; n++) y[n] = (int16_t)ACC_YBUF(n);
    ACC_STATUS = ACC_ST_DONE;
}

// ------------------------------------------------------------------ 3. FC layer
// out[o] = clamp_int8( max(0, bias[o] + sum_i w[o][i] * x[i]) >> 6 )
NOINLINE static void fc_scalar(int8_t *out) {
    for (int o = 0; o < NO; o++) {
        int32_t s = bias[o];
        for (int i = 0; i < NI; i++) s += win[o][i] * xin[i];
        if (s < 0) s = 0;
        s >>= 6;
        out[o] = (int8_t)(s > 127 ? 127 : s);
    }
}
NOINLINE static void fc_simd(int8_t *out) {
    const uint32_t *x = (const uint32_t *)xin;
    for (int o = 0; o < NO; o++) {
        const uint32_t *w = (const uint32_t *)win[o];
        uint32_t s0 = (uint32_t)bias[o], s1 = 0, s2 = 0, s3 = 0;
        for (int i = 0; i < NI / 4; i += 4) {
            s0 = pm4adda_b(s0, w[i], x[i]);
            s1 = pm4adda_b(s1, w[i + 1], x[i + 1]);
            s2 = pm4adda_b(s2, w[i + 2], x[i + 2]);
            s3 = pm4adda_b(s3, w[i + 3], x[i + 3]);
        }
        int32_t s = (int32_t)(s0 + s1 + s2 + s3);
        if (s < 0) s = 0;
        s >>= 6;
        out[o] = (int8_t)(s > 127 ? 127 : s);
    }
}

int main(void) {
    uart_init(UART_DIV);
    printf("\n=== OnionSoC v2.2 packed-SIMD benchmark ===\n");
    for (int i = 0; i < NMAX; i++) { a8[i] = (int8_t)rnd(); b8[i] = (int8_t)rnd(); }
    a8[0] = -128; b8[0] = -128; a8[1] = 127; b8[1] = -128;          // extremes in lane 0 / 1
    for (int i = 0; i < N_X; i++)
        xs[i] = (int16_t)(((i / 16) & 1 ? 12000 : -12000) + (int16_t)(rnd() & 0x0FFF) - 2048);
    xs[N_X] = xs[N_X + 1] = 0;
    for (int i = 0; i < N_X + 1; i++) xs1[i] = xs[i + 1];
    for (int k = 0; k < TAPS; k++) ws[k] = (int16_t)(32768 / TAPS - 37 * k);
    for (int o = 0; o < NO; o++) {
        bias[o] = (int32_t)(rnd() & 0x3FFF) - 0x2000;
        for (int i = 0; i < NI; i++) win[o][i] = (int8_t)rnd();
    }
    for (int i = 0; i < NI; i++) xin[i] = (int8_t)(rnd() & 0x7F);    // post-ReLU activations: >= 0

    uint32_t c0, cs, cv, ca;
    int32_t rs, rv, ra;
    // ---- 1
    for (int n = 64; n <= 256; n *= 4) {
        printf("\n-- int8 dot product, %d elements --\n", n);
        dot8_scalar(a8, b8, n); dot8_simd(a8, b8, n);
        c0 = read_mcycle(); rs = dot8_scalar(a8, b8, n); cs = read_mcycle() - c0;
        c0 = read_mcycle(); rv = dot8_simd(a8, b8, n);   cv = read_mcycle() - c0;
        c0 = read_mcycle(); ra = dot_accel(a8, b8, n);   ca = read_mcycle() - c0;
        printf("    result %d\n", rs);
        ratio("RV32IM", cs, cs); ratio("SIMD (PM4ADDA.B)", cs, cv); ratio("accelerator, end to end", cs, ca);
        printf("  dot%d: SIMD %u.%02ux, accel %u.%02ux\n", n, cs / cv, (cs % cv) * 100 / cv,
               cs / ca, (cs % ca) * 100 / ca);
        check("SIMD and accelerator match scalar", rv == rs && ra == rs);
    }
    // ---- 2
    printf("\n-- Q15 FIR, %d taps x %d samples --\n", TAPS, N_X);
    fir_scalar(y_ref); fir_simd(y_simd);
    c0 = read_mcycle(); fir_scalar(y_ref); cs = read_mcycle() - c0;
    c0 = read_mcycle(); fir_simd(y_simd);  cv = read_mcycle() - c0;
    c0 = read_mcycle(); fir_accel(y_acc);  ca = read_mcycle() - c0;
    ratio("RV32IM", cs, cs); ratio("SIMD (PM2ADDA.H)", cs, cv); ratio("accelerator, end to end", cs, ca);
    printf("  fir: SIMD %u.%02ux, accel %u.%02ux\n", cs / cv, (cs % cv) * 100 / cv, cs / ca, (cs % ca) * 100 / ca);
    int ok_v = 1, ok_a = 1;
    for (int n = 0; n < N_Y; n++) { ok_v &= y_simd[n] == y_ref[n]; ok_a &= y_acc[n] == y_ref[n]; }
    check("SIMD FIR bit-exact", ok_v);
    check("accelerator FIR bit-exact", ok_a);
    // ---- 3
    printf("\n-- int8 fully-connected layer %d -> %d, ReLU, requantised --\n", NI, NO);
    fc_scalar(out_ref); fc_simd(out_simd);
    c0 = read_mcycle(); fc_scalar(out_ref); cs = read_mcycle() - c0;
    c0 = read_mcycle(); fc_simd(out_simd);  cv = read_mcycle() - c0;
    ratio("RV32IM", cs, cs); ratio("SIMD (PM4ADDA.B)", cs, cv);
    printf("  fc: SIMD %u.%02ux\n", cs / cv, (cs % cv) * 100 / cv);
    int ok = 1, nz = 0;
    for (int o = 0; o < NO; o++) { ok &= out_simd[o] == out_ref[o]; nz += out_ref[o] != 0; }
    check("SIMD layer bit-exact (and not all zero)", ok && nz > 2);

    printf("\n%s\n", failures ? "SIMD BENCH FAILED" : "SIMD BENCH PASSED");
    return failures;
}
