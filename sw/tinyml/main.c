// main.c — tiny ML on OnionSoC v2.2: an int8 MNIST CNN, run with plain RV32IM
// and with the packed-SIMD unit, on the first N_IMAGES images of the MNIST test
// set (embedded in the image; they are not cherry-picked).
//
// For every image both paths must reproduce the Python golden model's 10 logits
// exactly (model/tinyml/quant.py); the program exits non-zero otherwise.
// Reported: accuracy on these images, cycles per inference (mean over all of
// them, cold-ish caches as in real use: each image is new data), the per-layer
// split, speedup, and inferences per second at CLK_HZ.
#include <stdint.h>
#include "soc.h"
#include "lib.h"
#include "nn.h"
#include "model_weights.h"
#include "test_vectors.h"

#ifndef N_RUN                       // images to run (all by default; fewer for quick sims)
#define N_RUN N_IMAGES
#endif
#ifndef CLK_HZ
#define CLK_HZ 71428571u            // the Arty build: 1 GHz VCO / 14
#endif

static nn_buf_t buf;
static const char *stage_name[N_STAGES] = {"conv1 3x3 1->8 ", "maxpool 26->13 ", "conv2 3x3 8->16",
                                           "maxpool 11->5  ", "fc 400->10     "};
static const uint32_t stage_macs[N_STAGES] = {A1 * A1 * C1 * 9, 0, A2 * A2 * C2 * 72, 0, NFLAT * NCLS};
extern char _end[], _start[];

static uint32_t timer(void) { return read_mcycle(); }

static void load_image(int i) {
    const uint32_t *s = (const uint32_t *)(const void *)&test_images[i * IMG * IMG];
    uint32_t *d = (uint32_t *)(void *)buf.in;
    for (int k = 0; k < IMG * IMG / 4; k++) d[k] = s[k];
}

static int same(const int32_t *a, const int32_t *b) {
    for (int k = 0; k < NCLS; k++) if (a[k] != b[k]) return 0;
    return 1;
}

static void x100(uint32_t num, uint32_t den) {          // prints num/den with 2 decimals
    uint32_t q = num / den, r = (uint32_t)(((uint64_t)(num % den) * 100 + den / 2) / den);
    if (r == 100) { q++; r = 0; }
    printf("%u.%02u", q, r);
}

static void show_digit(int i) {                         // 14x14 ASCII view (2x2 max)
    static const char shade[] = " .:o#";
    for (int y = 0; y < IMG; y += 2) {
        printf("    ");
        for (int x = 0; x < IMG; x += 2) {
            const uint8_t *p = &test_images[i * IMG * IMG + y * IMG + x];
            uint32_t m = p[0];
            if (p[1] > m) m = p[1];
            if (p[IMG] > m) m = p[IMG];
            if (p[IMG + 1] > m) m = p[IMG + 1];
            printf("%c%c", shade[m * 5 / 256], shade[m * 5 / 256]);
        }
        printf("\n");
    }
}

int main(void) {
    uart_init(UART_DIV);
    uint32_t wbytes = sizeof conv1_w + sizeof conv1_q + sizeof conv2_w + sizeof conv2_q
                    + sizeof fc_w + sizeof fc_b;
    uint32_t macs = 0;
    for (int s = 0; s < N_STAGES; s++) macs += stage_macs[s];
    printf("\n=== OnionSoC v2.2 tiny ML: int8 MNIST CNN ===\n");
    printf("  28x28 -> conv3x3x8 -> pool -> conv3x3x16 -> pool -> fc10\n");
    printf("  %u MACs per image, model %u bytes, activations %u bytes, program+data %u bytes of 65536\n",
           macs, wbytes, (uint32_t)sizeof buf, (uint32_t)(_end - _start));

    int failures = 0, correct = 0;
    uint32_t cyc_s = 0, cyc_v = 0;
    int32_t ls[NCLS], lv[NCLS];

    // pass 1: whole inferences, no per-layer timing inside
    nn_timer = 0;
    for (int i = 0; i < N_RUN; i++) {
        load_image(i);
        uint32_t t0 = read_mcycle();
        int ps = nn_infer_scalar(&buf, ls);
        uint32_t t1 = read_mcycle();
        int pv = nn_infer_simd(&buf, lv);
        uint32_t t2 = read_mcycle();
        cyc_s += t1 - t0;
        cyc_v += t2 - t1;
        const int32_t *g = &golden_logits[i * NCLS];
        int ok = same(ls, g) && same(lv, g) && ps == pv;
        if (!ok) { failures++; printf("  image %d: MISMATCH (scalar %d, SIMD %d)\n", i, ps, pv); }
        correct += pv == test_labels[i];
        if (i == 0) {
            printf("\n  test image 0 (label %u):\n", test_labels[0]);
            show_digit(0);
            printf("  predicted %d   logits:", pv);
            for (int k = 0; k < NCLS; k++) printf(" %d", lv[k]);
            printf("\n  scalar %u cycles, SIMD %u cycles\n\n", t1 - t0, t2 - t1);
        }
    }
    printf("  predictions:");
    for (int i = 0; i < N_RUN; i++) {
        load_image(i);
        int p = nn_infer_simd(&buf, lv);
        printf("%s%d%s", i % 20 ? "" : "\n    ", p, p == test_labels[i] ? " " : "x");
    }
    printf("\n  (x = wrong)\n\n");

    // pass 2: per-layer cycles, summed over all images
    uint32_t st_s[N_STAGES] = {0}, st_v[N_STAGES] = {0};
    nn_timer = timer;
    for (int i = 0; i < N_RUN; i++) {
        load_image(i);
        nn_infer_scalar(&buf, ls);
        for (int s = 0; s < N_STAGES; s++) st_s[s] += nn_stage_cycles[s];
        nn_infer_simd(&buf, lv);
        for (int s = 0; s < N_STAGES; s++) st_v[s] += nn_stage_cycles[s];
    }
    nn_timer = 0;
    printf("  per layer, mean cycles per image   RV32IM     SIMD   speedup\n");
    for (int s = 0; s < N_STAGES; s++) {
        printf("    %s               %7u  %7u   ", stage_name[s], st_s[s] / N_RUN, st_v[s] / N_RUN);
        x100(st_s[s], st_v[s]);
        printf("x\n");
    }

    uint32_t ms = cyc_s / N_RUN, mv = cyc_v / N_RUN;
    printf("\n  %d of %d images correct (int8 model on all 10,000: 98.85%%)\n", correct, N_RUN);
    printf("  logits bit-exact vs Python golden model: %s (%d mismatches)\n", failures ? "NO" : "yes", failures);
    printf("  RV32IM: %u cycles/inference = ", ms);
    x100(CLK_HZ, ms);
    printf(" inferences/s at %u Hz\n", CLK_HZ);
    printf("  SIMD:   %u cycles/inference = ", mv);
    x100(CLK_HZ, mv);
    printf(" inferences/s\n");
    printf("  speedup ");
    x100(cyc_s, cyc_v);
    printf("x, SIMD ");
    x100(macs, mv);
    printf(" MACs/cycle\n");
    printf("\nTINYML %s\n", failures ? "FAILED" : "PASSED");
    return failures ? 1 : 0;
}
