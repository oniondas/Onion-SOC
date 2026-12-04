// host_test.c — runs nn.c (both paths) on the host over all 10,000 MNIST test
// images and compares every logit with the Python golden model.
//   make host   (needs model/tinyml/data/ and golden_logits.bin from quant.py)
// The SIMD path uses simd_host.h, a plain-C model of the two instructions; the
// real instructions are checked on the SoC (simulation and board) by main.c.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>
#include "nn.h"

static unsigned char *gunzip(const char *path, size_t *n) {
    gzFile f = gzopen(path, "rb");
    if (!f) { perror(path); exit(2); }
    size_t cap = 1 << 24, len = 0;
    unsigned char *buf = malloc(cap);
    int r;
    while ((r = gzread(f, buf + len, (unsigned)(cap - len))) > 0) len += (size_t)r;
    gzclose(f);
    *n = len;
    return buf;
}

int main(int argc, char **argv) {
    const char *dir = argc > 1 ? argv[1] : "../../model/tinyml";
    char p[512];
    size_t ni, nl, ng;
    snprintf(p, sizeof p, "%s/data/t10k-images-idx3-ubyte.gz", dir);
    unsigned char *img = gunzip(p, &ni) + 16;
    snprintf(p, sizeof p, "%s/data/t10k-labels-idx1-ubyte.gz", dir);
    unsigned char *lab = gunzip(p, &nl) + 8;
    snprintf(p, sizeof p, "%s/golden_logits.bin", dir);
    FILE *g = fopen(p, "rb");
    if (!g) { perror(p); return 2; }
    static int32_t gold[10000][NCLS];
    ng = fread(gold, sizeof gold[0], 10000, g);
    fclose(g);
    static nn_buf_t b;
    int bad_s = 0, bad_v = 0, ok_s = 0, ok_v = 0;
    for (size_t i = 0; i < ng; i++) {
        int32_t ls[NCLS], lv[NCLS];
        memcpy(b.in, img + i * 784, 784);
        int ps = nn_infer_scalar(&b, ls);
        int pv = nn_infer_simd(&b, lv);
        bad_s += memcmp(ls, gold[i], sizeof ls) != 0;
        bad_v += memcmp(lv, gold[i], sizeof lv) != 0;
        ok_s += ps == lab[i];
        ok_v += pv == lab[i];
    }
    printf("%zu images: scalar %d logit mismatches, SIMD %d; accuracy scalar %.2f%%, SIMD %.2f%%\n",
           ng, bad_s, bad_v, 100.0 * ok_s / ng, 100.0 * ok_v / ng);
    return (bad_s || bad_v || ng != 10000) ? 1 : 0;
}
