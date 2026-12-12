// irq.h — interrupt driver for the v2.2 CLIC (core-local interrupt controller)
//
// What the CLIC gives us (docs/v2.2/clic.md): 32 interrupt IDs, each with its own
// enable, pending bit, trigger type and 3-bit level. A higher level preempts a
// lower one. Two ways to reach a handler:
//
//   irq_attach()           "common entry". Every such interrupt goes to one
//                          assembly routine (irq_entry.S) that saves the
//                          caller-saved registers, then loops on the mnxti CSR:
//                          each read claims the best pending interrupt and
//                          returns a pointer to its vector-table slot. Handlers
//                          are ordinary C functions. Several pending interrupts
//                          are served back to back with one register save
//                          ("tail chaining"), and higher levels can preempt.
//
//   irq_attach_vectored()  "hardware vectored" (shv = 1). The hart itself loads
//                          the handler address from the table and jumps there.
//                          No dispatch code at all, 2 cycles slower to the first
//                          instruction than the common entry's first instruction,
//                          but many cycles sooner to useful work. The handler must
//                          be declared __attribute__((interrupt("machine"))) so
//                          the compiler saves what it uses and ends with mret.
//
// Levels: this driver sets cliccfg.mnlbits = 8, so all 3 implemented ctl bits are
// level (8 levels, no sub-priority). level 0..7 below maps to clicintctl = level<<5.
// Within one level the higher ID wins.
//
// THE FENCE.I RULE: the hart fetches vector-table entries through the I-cache,
// like instructions, and the D-cache is write-back. A table entry written by a
// store is invisible to the fetch path until FENCE.I writes it back and drops
// the I-cache's copy. irq_attach*() does that for you; code that edits
// irq_vector_table directly must do it too.
#ifndef DRV_IRQ_H
#define DRV_IRQ_H
#include <stdint.h>
#include "drv_common.h"
#include "csr.h"

typedef void (*irq_handler_t)(void);

#define IRQ_NUM     32
#define IRQ_LEVEL   0u                /* trigger flags for irq_attach */
#define IRQ_EDGE    CLIC_ATTR_EDGE
#define IRQ_NEG     CLIC_ATTR_NEG     /* falling edge / active low */

extern irq_handler_t irq_vector_table[IRQ_NUM];
extern volatile uint32_t irq_entry_count;   // common-entry trap entries (statistics)

void irq_init(void);
drv_err_t irq_attach(unsigned id, irq_handler_t fn, unsigned level, unsigned flags);
drv_err_t irq_attach_vectored(unsigned id, irq_handler_t isr, unsigned level, unsigned flags);
void irq_detach(unsigned id);

static inline void irq_enable(unsigned id)  { CLIC_IE(id) = 1; }
static inline void irq_disable(unsigned id) { CLIC_IE(id) = 0; }
static inline void irq_pend(unsigned id)    { CLIC_IP(id) = 1; }   // edge-triggered IDs only
static inline void irq_unpend(unsigned id)  { CLIC_IP(id) = 0; }
static inline int  irq_pending(unsigned id) { return CLIC_IP(id) & 1; }

// Interrupts at or below this level are masked (mintthresh). The 8-bit level of
// a 0..7 level is (level << 5) | 0x1F, so the threshold uses the same encoding.
static inline void irq_set_threshold(unsigned level) {
    csr_write(0x347, level > 7 ? 0xFFu : ((level << 5) | 0x1Fu));
}
static inline void irq_clear_threshold(void) { csr_write(0x347, 0); }

// Called for synchronous exceptions (illegal instruction, misaligned access,
// ecall, ...). Returns the address to resume at. The default prints and stops.
uint32_t exc_handler(uint32_t mcause, uint32_t mepc);

#endif
