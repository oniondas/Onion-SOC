// ringbuf.h — single-producer / single-consumer byte ring buffer
//
// Why: the UART has a 16-byte FIFO. At 115 200 Bd a byte arrives every 87 us,
// so the FIFO overflows if the main loop is busy for 1.4 ms. A ring buffer in
// SRAM, filled by the RX interrupt and emptied by the main loop, stretches that
// to as long as the buffer is (256 bytes = 22 ms).
//
// Layout
//      buf: [ . . . D A T A . . . ]       head = next slot to write
//                   ^tail   ^head          tail = next slot to read
//   head and tail are free-running 32-bit counters, not indices. The slot is
//   counter & (SIZE-1), so SIZE must be a power of two.
//     used  = head - tail      (unsigned subtraction also works after wrap-round)
//     free  = SIZE - used
//     empty : head == tail     full : head - tail == SIZE
//   Free-running counters avoid the classic "is head == tail empty or full?"
//   ambiguity without wasting a slot.
//
// Why no lock is needed
//   Exactly one side writes each counter: the producer writes head, the consumer
//   writes tail. A 32-bit aligned store is atomic on RV32 (one sw instruction),
//   so the other side sees either the old or the new value, never half of each.
//   The order matters: the producer must store the byte BEFORE it publishes the
//   new head, and the consumer must load the byte BEFORE it publishes the new
//   tail. barrier() stops the compiler from reordering those; the in-order core
//   and bus keep them in order in hardware. This works when one side is an ISR
//   and the other the main loop, which is the only way the drivers use it.
//   (A multi-core system would need real memory fences: fence rw,rw.)
#ifndef DRV_RINGBUF_H
#define DRV_RINGBUF_H
#include <stdint.h>
#include "drv_common.h"

typedef struct {
    volatile uint32_t head;     // written only by the producer
    volatile uint32_t tail;     // written only by the consumer
    uint32_t mask;              // SIZE - 1
    uint8_t *buf;
} ringbuf_t;

static inline void rb_init(ringbuf_t *r, uint8_t *storage, uint32_t size_pow2) {
    r->head = r->tail = 0;
    r->mask = size_pow2 - 1u;
    r->buf = storage;
}
static inline uint32_t rb_used(const ringbuf_t *r) { return r->head - r->tail; }
static inline uint32_t rb_free(const ringbuf_t *r) { return r->mask + 1u - (r->head - r->tail); }
static inline int rb_empty(const ringbuf_t *r) { return r->head == r->tail; }

// Producer side. Returns 0 if the buffer was full (byte dropped).
static inline int rb_put(ringbuf_t *r, uint8_t b) {
    uint32_t h = r->head;
    if (h - r->tail > r->mask) return 0;
    r->buf[h & r->mask] = b;
    barrier();                  // data first ...
    r->head = h + 1u;           // ... then publish it
    return 1;
}

// Consumer side. Returns -1 if empty.
static inline int rb_get(ringbuf_t *r) {
    uint32_t t = r->tail;
    if (t == r->head) return -1;
    uint8_t b = r->buf[t & r->mask];
    barrier();                  // read the data before freeing the slot
    r->tail = t + 1u;
    return b;
}

#endif
