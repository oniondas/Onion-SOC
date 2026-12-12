// drv_common.h — shared definitions for the OnionSoC driver layer
//
// Why a driver layer at all
//   soc.h gives every register a name, which is enough for a test that pokes one
//   block. Real firmware needs more: a baud divisor computed from the clock, an
//   interrupt handler that is registered once and then just works, ring buffers
//   that make a 16-byte FIFO look like an endless stream, and cache maintenance
//   that nobody forgets around a DMA. The drivers put each of those rules in
//   exactly one place. They cost a few cycles per call over raw register writes;
//   docs/drivers/BENCHMARKS.md measures how many.
//
// Conventions used by every driver
//   * One instance of each peripheral, so there are no handles: uart_send(), not
//     uart_send(&uart0, ...).
//   * Functions that can fail return drv_err_t: 0 is success, negative is an error.
//   * "Blocking" functions spin on a status bit. "_async" functions start the
//     work and return; completion is reported by a callback that runs in the
//     interrupt handler, so it must be short and must not block.
//   * The core clock is SOC_CLK_HZ. Every divisor is computed from it, so the
//     same source builds for the simulator (any value; 100 MHz by default) and for
//     the Arty board (-DSOC_CLK_HZ=71428571 for the 71.4 MHz v2.2 bitstream).
#ifndef DRV_COMMON_H
#define DRV_COMMON_H
#include <stdint.h>
#include <stddef.h>
#include "soc.h"

#ifndef SOC_CLK_HZ
#define SOC_CLK_HZ 100000000u
#endif

typedef int drv_err_t;
#define DRV_OK        0
#define DRV_EINVAL   (-1)   /* argument out of range */
#define DRV_EBUSY    (-2)   /* the block is already doing something */
#define DRV_ETIMEOUT (-3)   /* gave up waiting */
#define DRV_ENACK    (-4)   /* I2C: the target did not acknowledge */
#define DRV_EARB     (-5)   /* I2C: arbitration lost to another master */
#define DRV_EBUS     (-6)   /* DMA: bus error response */

typedef void (*drv_cb_t)(void *arg, drv_err_t status);

// Divide and round to the nearest integer (unsigned). Used for every divisor:
// rounding to nearest halves the worst-case frequency error compared with
// truncation.
#define DIV_ROUND(n, d) (((n) + (d) / 2u) / (d))
// Divide and round up: used where the result must not exceed a frequency limit.
#define DIV_CEIL(n, d)  (((n) + (d) - 1u) / (d))

// Compiler barrier: stops the compiler from moving memory accesses across it.
// It emits no instruction. On this single, in-order hart with an in-order bus,
// that is all the ordering a ring buffer shared with an ISR needs.
#define barrier() __asm__ volatile("" ::: "memory")

#endif
