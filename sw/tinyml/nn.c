// nn.c — int8 inference kernels for the tiny-ML MNIST CNN, scalar and SIMD.
// Written from scratch for OnionSoC; the maths is in docs/v2.2/tinyml.md and the
// golden model in model/tinyml/quant.py. Both paths must give identical logits.
#include "nn.h"
#include "model_weights.h"
#ifdef NN_HOST
#include "simd_host.h"
#define NOINLINE __attribute__((noinline))
#define LDW(p, i)        ((p)[i])
#define VPM4(acc, w, x)  pm4addasu_b(acc, w, x)
#else
#include "simd.h"
#define NOINLINE __attribute__((noipa))
// Hand-scheduled forms for the hot loops. GCC sees `.insn` as an opaque asm and
// puts each weight load right in front of the PM4ADDASU.B that uses it, which
// costs a load-use bubble on every multiply-add instruction. Making the load and
// the dot product both `asm volatile` pins their order (volatile asms are never
// reordered against each other), so the C below decides the schedule.
#define LDW(p, i) ({ uint32_t _v; \
    __asm__ volatile ("lw %0, %1" : "=r"(_v) : "m"((p)[i])); _v; })
#define VPM4(acc, w, x) ({ uint32_t _r = (acc); \
    __asm__ volatile (".insn r 0x3B, 5, 0x76, %0, %1, %2" : "+r"(_r) : "r"(w), "r"(x)); _r; })   // PM4ADDASU.B
#endif

uint32_t nn_stage_cycles[N_STAGES];
uint32_t (*nn_timer)(void);

// ------------------------------------------------------------------ requant
// q = clamp((acc * M0 + 2^(r-1)) >> r, 0, 255), with r = 32 + k, k >= 1.
// Write acc * M0 = hi * 2^32 + lo (0 <= lo < 2^32). Because the rounding term
// 2^(r-1) = 2^(k-1) * 2^32 is a whole multiple of 2^32, adding it cannot carry
// out of lo, so
//     (acc*M0 + 2^(r-1)) >> r  =  floor((hi + 2^(k-1) + lo/2^32) / 2^k)
//                              =  (hi + 2^(k-1)) >> k
// (an integer plus a fraction < 1 floors the same as the integer). The low word
// is never needed: one MULH, one add, one shift, exactly equal to the 64-bit
// formula the Python model uses. quant.py asserts k >= 1 for every channel.
// Per output channel {bias, M0} sit together (one pointer walks them; the bias
// is added by the caller before the sum). k is one constant per layer, so the
// rounding term and the shift are immediates.
static inline uint32_t requant(int32_t acc, int32_t m0, int k) {
    int32_t hi = (int32_t)(((int64_t)acc * m0) >> 32);        // MULH
    int32_t q = (hi + (1 << (k - 1))) >> k;
    return q < 0 ? 0 : q > 255 ? 255 : (uint32_t)q;          // ReLU + saturate
}

static inline void stamp(int stage, uint32_t *t) {
    if (nn_timer) { uint32_t n = nn_timer(); nn_stage_cycles[stage] = n - *t; *t = nn_timer(); }
}

static int argmax(const int32_t *v) {
    int best = 0;
    for (int i = 1; i < NCLS; i++) if (v[i] > v[best]) best = i;
    return best;
}

// ================================================================== scalar
// conv1: 1 input channel, 8 output channels, 3x3 valid. The 9 pixels under the
// kernel are loaded once per output pixel and reused by all 8 channels (the same
// reuse the SIMD kernel gets), leaving 9 weight loads + 9 MACs per output.
NOINLINE static void conv1_scalar(const uint8_t *in, uint8_t *out) {
    for (int oy = 0; oy < A1; oy++)
        for (int ox = 0; ox < A1; ox++) {
            const uint8_t *p = &in[oy * IMG + ox];
            int32_t x0 = p[0], x1 = p[1], x2 = p[2];
            int32_t x3 = p[IMG], x4 = p[IMG + 1], x5 = p[IMG + 2];
            int32_t x6 = p[2 * IMG], x7 = p[2 * IMG + 1], x8 = p[2 * IMG + 2];
            const int8_t *w = conv1_w;                          // rows of 4, 4th tap = 0
            for (int c = 0; c < C1; c++, w += 12) {
                int32_t acc = conv1_q[2 * c]
                    + w[0] * x0 + w[1] * x1 + w[2] * x2
                    + w[4] * x3 + w[5] * x4 + w[6] * x5
                    + w[8] * x6 + w[9] * x7 + w[10] * x8;
                *out++ = (uint8_t)requant(acc, conv1_q[2 * c + 1], CONV1_K);
            }
        }
}

// conv2: 8 -> 16 channels. In HWC the three input pixels under one kernel row
// are 24 contiguous bytes, matching the weight layout [oc][ky][kx][ic].
NOINLINE static void conv2_scalar(const uint8_t *in, uint8_t *out) {
    for (int oy = 0; oy < A2; oy++)
        for (int ox = 0; ox < A2; ox++)
            for (int c = 0; c < C2; c++) {
                const int8_t *w = &conv2_w[c * 72];
                int32_t acc = conv2_q[2 * c];
#pragma GCC unroll 3
                for (int ky = 0; ky < 3; ky++) {
                    const uint8_t *p = &in[((oy + ky) * P1 + ox) * C1];
#pragma GCC unroll 8
                    for (int i = 0; i < 3 * C1; i++) acc += w[ky * 24 + i] * p[i];
                }
                *out++ = (uint8_t)requant(acc, conv2_q[2 * c + 1], CONV2_K);
            }
}

// 2x2 max-pool, stride 2, HWC; an odd last row/column is dropped (floor).
NOINLINE static void pool_scalar(const uint8_t *in, int side, int ch, uint8_t *out) {
    int os = side / 2;
    for (int y = 0; y < os; y++)
        for (int x = 0; x < os; x++) {
            const uint8_t *p = &in[(2 * y * side + 2 * x) * ch];
            for (int c = 0; c < ch; c++) {
                uint32_t m = p[c], v;
                v = p[ch + c];                 if (v > m) m = v;
                v = p[side * ch + c];          if (v > m) m = v;
                v = p[side * ch + ch + c];     if (v > m) m = v;
                *out++ = (uint8_t)m;
            }
        }
}

NOINLINE static void fc_scalar(const uint8_t *in, int32_t *logits) {
    for (int o = 0; o < NCLS; o++) {
        const int8_t *w = &fc_w[o * NFLAT];
        int32_t acc = fc_b[o];
#pragma GCC unroll 8
        for (int i = 0; i < NFLAT; i++) acc += w[i] * in[i];
        logits[o] = acc;
    }
}

int nn_infer_scalar(nn_buf_t *b, int32_t *logits) {
    uint32_t t = nn_timer ? nn_timer() : 0;
    conv1_scalar(b->in, b->a1);              stamp(ST_CONV1, &t);
    pool_scalar(b->a1, A1, C1, b->p1);     stamp(ST_POOL1, &t);
    conv2_scalar(b->p1, b->a2);            stamp(ST_CONV2, &t);
    pool_scalar(b->a2, A2, C2, b->p2);     stamp(ST_POOL2, &t);
    fc_scalar(b->p2, logits);              stamp(ST_FC, &t);
    return argmax(logits);
}

// ================================================================== SIMD
// Every kernel works on 32-bit words: 4 uint8 activations, or 4 int8 weights.
// PM4ADDASU.B(acc, w, x) = acc + w0*x0 + w1*x1 + w2*x2 + w3*x3 (w signed, x unsigned).
#define W32(p, i) (((const uint32_t *)(const void *)(p))[i])

// conv1: one image row under one kernel row is 3 pixels, padded to a 4-byte
// window whose 4th byte meets the zero 4th tap. The window for column ox is
// bytes ox..ox+3 of the row, generally not word-aligned, so it is assembled from
// the two aligned words around it (a funnel shift). Each window is built once
// per output pixel and reused by all 8 output channels: 3 instructions per
// output instead of 9 multiply-adds.
NOINLINE static void conv1_simd(const uint8_t *in, uint8_t *out) {
    for (int oy = 0; oy < A1; oy++)
        for (int ox = 0; ox < A1; ox++) {
            const uint32_t *w = (const uint32_t *)(const void *)conv1_w;   // [8][3] words
            uint32_t win[3];
            int s = (ox & 3) * 8;
#pragma GCC unroll 3
            for (int ky = 0; ky < 3; ky++) {
                const uint32_t *r = (const uint32_t *)(const void *)&in[(oy + ky) * IMG + (ox & ~3)];
                win[ky] = s ? (r[0] >> s) | (r[1] << (32 - s)) : r[0];
            }
            const int32_t *q4 = conv1_q;
#pragma GCC unroll 8
            for (int c = 0; c < C1; c++, w += 3, q4 += 2) {
                uint32_t acc = (uint32_t)q4[0];
                uint32_t w0 = LDW(w, 0), w1 = LDW(w, 1), w2 = LDW(w, 2);
                acc = VPM4(acc, w0, win[0]);
                acc = VPM4(acc, w1, win[1]);
                acc = VPM4(acc, w2, win[2]);
                *out++ = (uint8_t)requant((int32_t)acc, q4[1], CONV1_K);
            }
        }
}

// conv2: the 3x3x8 input patch is 18 words (3 rows of 6). It is loaded into
// registers once per output pixel and reused by all 16 output channels, so the
// inner loop is one weight load + one PM4ADDASU.B per 4 multiply-adds.
NOINLINE static void conv2_simd(const uint8_t *in, uint8_t *out) {
    const uint32_t *wt = (const uint32_t *)(const void *)conv2_w;  // [16][18] words
    for (int oy = 0; oy < A2; oy++)
        for (int ox = 0; ox < A2; ox++) {
            const uint32_t *r0 = &W32(in, ((oy + 0) * P1 + ox) * 2);
            const uint32_t *r1 = &W32(in, ((oy + 1) * P1 + ox) * 2);
            const uint32_t *r2 = &W32(in, ((oy + 2) * P1 + ox) * 2);
            uint32_t x0 = r0[0], x1 = r0[1], x2 = r0[2], x3 = r0[3], x4 = r0[4], x5 = r0[5];
            uint32_t x6 = r1[0], x7 = r1[1], x8 = r1[2], x9 = r1[3], x10 = r1[4], x11 = r1[5];
            uint32_t x12 = r2[0], x13 = r2[1], x14 = r2[2], x15 = r2[3], x16 = r2[4], x17 = r2[5];
            const uint32_t *w = wt;
            const int32_t *q4 = conv2_q;
            for (int c = 0; c < C2; c++, w += 18, q4 += 2) {
                // Two accumulator chains, and each weight is loaded two
                // instructions before its use, so neither a load-use stall nor
                // an accumulator dependence ever holds the pipeline.
                uint32_t a = (uint32_t)q4[0], b = 0;
                uint32_t u = LDW(w, 0), v = LDW(w, 1);
                a = VPM4(a, u, x0);   u = LDW(w, 2);   b = VPM4(b, v, x1);   v = LDW(w, 3);
                a = VPM4(a, u, x2);   u = LDW(w, 4);   b = VPM4(b, v, x3);   v = LDW(w, 5);
                a = VPM4(a, u, x4);   u = LDW(w, 6);   b = VPM4(b, v, x5);   v = LDW(w, 7);
                a = VPM4(a, u, x6);   u = LDW(w, 8);   b = VPM4(b, v, x7);   v = LDW(w, 9);
                a = VPM4(a, u, x8);   u = LDW(w, 10);  b = VPM4(b, v, x9);   v = LDW(w, 11);
                a = VPM4(a, u, x10);  u = LDW(w, 12);  b = VPM4(b, v, x11);  v = LDW(w, 13);
                a = VPM4(a, u, x12);  u = LDW(w, 14);  b = VPM4(b, v, x13);  v = LDW(w, 15);
                a = VPM4(a, u, x14);  u = LDW(w, 16);  b = VPM4(b, v, x15);  v = LDW(w, 17);
                a = VPM4(a, u, x16);                   b = VPM4(b, v, x17);
                *out++ = (uint8_t)requant((int32_t)(a + b), q4[1], CONV2_K);
            }
        }
}

// 2x2 max-pool on words: PMAXU.B takes the max of 4 channels at once, three of
// them per output word. ch must be a multiple of 4 (8 and 16 here).
NOINLINE static void pool_simd(const uint8_t *in, int side, int ch, uint8_t *out) {
    int os = side / 2, cw = ch / 4, row = side * cw;
    const uint32_t *pi = (const uint32_t *)(const void *)in;
    uint32_t *po = (uint32_t *)(void *)out;
    for (int y = 0; y < os; y++)
        for (int x = 0; x < os; x++) {
            const uint32_t *p = &pi[(2 * y * side + 2 * x) * cw];
            for (int c = 0; c < cw; c++)
                *po++ = pmaxu_b(pmaxu_b(p[c], p[cw + c]), pmaxu_b(p[row + c], p[row + cw + c]));
        }
}

NOINLINE static void fc_simd(const uint8_t *in, int32_t *logits) {
    const uint32_t *x = (const uint32_t *)(const void *)in;
    for (int o = 0; o < NCLS; o++) {
        const uint32_t *w = (const uint32_t *)(const void *)&fc_w[o * NFLAT];
        uint32_t s0 = (uint32_t)fc_b[o], s1 = 0, s2 = 0, s3 = 0;
        for (int i = 0; i < NFLAT / 4; i += 4) {               // 100 words, 25 passes
            s0 = pm4addasu_b(s0, w[i], x[i]);
            s1 = pm4addasu_b(s1, w[i + 1], x[i + 1]);
            s2 = pm4addasu_b(s2, w[i + 2], x[i + 2]);
            s3 = pm4addasu_b(s3, w[i + 3], x[i + 3]);
        }
        logits[o] = (int32_t)(s0 + s1 + s2 + s3);
    }
}

int nn_infer_simd(nn_buf_t *b, int32_t *logits) {
    uint32_t t = nn_timer ? nn_timer() : 0;
    conv1_simd(b->in, b->a1);                stamp(ST_CONV1, &t);
    pool_simd(b->a1, A1, C1, b->p1);       stamp(ST_POOL1, &t);
    conv2_simd(b->p1, b->a2);              stamp(ST_CONV2, &t);
    pool_simd(b->a2, A2, C2, b->p2);       stamp(ST_POOL2, &t);
    fc_simd(b->p2, logits);                stamp(ST_FC, &t);
    return argmax(logits);
}
