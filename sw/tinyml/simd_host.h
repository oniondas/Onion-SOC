// simd_host.h — plain-C stand-ins for the two packed-SIMD intrinsics the tiny-ML
// kernels use, so nn.c can be compiled for the host (x86/ARM) and checked
// against the Python golden model on all 10,000 MNIST test images.
// Same semantics as model/psimd.py (draft 020): lane products summed into rd,
// wrapping modulo 2^32; PMAXU.B is a lane-wise unsigned max.
#ifndef SIMD_HOST_H
#define SIMD_HOST_H
#include <stdint.h>

static inline uint32_t pm4addasu_b(uint32_t acc, uint32_t a, uint32_t b) {
    for (int i = 0; i < 4; i++)
        acc += (uint32_t)((int32_t)(int8_t)(a >> (8 * i)) * (int32_t)(uint8_t)(b >> (8 * i)));
    return acc;
}
static inline uint32_t pmaxu_b(uint32_t a, uint32_t b) {
    uint32_t r = 0;
    for (int i = 0; i < 4; i++) {
        uint32_t x = (a >> (8 * i)) & 0xFF, y = (b >> (8 * i)) & 0xFF;
        r |= (x > y ? x : y) << (8 * i);
    }
    return r;
}
#endif
