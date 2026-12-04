// nn.h — int8 inference kernels for the tiny-ML MNIST CNN (docs/v2.2/tinyml.md).
//
// Two implementations of every layer, same results bit for bit:
//   *_scalar  plain RV32IM C: one multiply-add per weight
//   *_simd    the v2.2 packed-SIMD unit: PM4ADDASU.B does four int8 x uint8
//             multiply-adds per instruction, PMAXU.B four max-pools
//
// Network: 28x28 --conv3x3,8,ReLU--> 26x26x8 --maxpool2--> 13x13x8
//                --conv3x3,16,ReLU--> 11x11x16 --maxpool2--> 5x5x16 --FC--> 10 logits
// Activations are uint8 in HWC order (channels last), weights int8, sums int32.
#ifndef ONION_NN_H
#define ONION_NN_H
#include <stdint.h>

#define IMG     28
#define C1      8
#define A1      26           // conv1 output side
#define P1      13           // after pool
#define C2      16
#define A2      11
#define P2      5
#define NFLAT   (P2 * P2 * C2)   // 400
#define NCLS    10

// Activation buffers of one inference. Word-aligned so the SIMD kernels can
// load four channels at once; `in` has 4 spare bytes because the conv1 window
// at the last column reads one word past the image (it multiplies a zero tap).
typedef struct {
    uint8_t in[IMG * IMG + 4] __attribute__((aligned(4)));
    uint8_t a1[A1 * A1 * C1]  __attribute__((aligned(4)));
    uint8_t p1[P1 * P1 * C1]  __attribute__((aligned(4)));
    uint8_t a2[A2 * A2 * C2]  __attribute__((aligned(4)));
    uint8_t p2[NFLAT]         __attribute__((aligned(4)));
} nn_buf_t;

// Cycle count of each stage of the last inference (filled only if the caller
// gives a timer; the firmware passes mcycle, the host test passes nothing).
enum { ST_CONV1, ST_POOL1, ST_CONV2, ST_POOL2, ST_FC, N_STAGES };
extern uint32_t nn_stage_cycles[N_STAGES];
extern uint32_t (*nn_timer)(void);

// Full network on the 28x28 image of raw pixels in b->in (the input buffer a
// camera or UART would fill). Writes 10 int32 logits, returns the argmax (the
// first index wins a tie).
int nn_infer_scalar(nn_buf_t *b, int32_t *logits);
int nn_infer_simd(nn_buf_t *b, int32_t *logits);

#endif
