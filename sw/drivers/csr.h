// csr.h — control and status register access, interrupt masking, cycle counter
//
// CSRs are not memory mapped: they are reached only by the csrr/csrw/csrs/csrc
// instructions, whose CSR number is part of the instruction. That is why these
// are macros: the number has to be a compile-time constant pasted into the asm.
#ifndef DRV_CSR_H
#define DRV_CSR_H
#include <stdint.h>

#define csr_read(csr)        ({ uint32_t v_; __asm__ volatile("csrr %0, " #csr : "=r"(v_)); v_; })
#define csr_write(csr, val)  __asm__ volatile("csrw " #csr ", %0" :: "rK"((uint32_t)(val)) : "memory")
#define csr_set(csr, bits)   __asm__ volatile("csrs " #csr ", %0" :: "rK"((uint32_t)(bits)) : "memory")
#define csr_clear(csr, bits) __asm__ volatile("csrc " #csr ", %0" :: "rK"((uint32_t)(bits)) : "memory")

// CLIC CSRs (v0.9 draft numbers; the assembler does not know their names)
#define CSR_MTVT       0x307
#define CSR_MNXTI      0x345
#define CSR_MINTTHRESH 0x347
#define CSR_MINTSTATUS 0xFB1

#define MSTATUS_MIE (1u << 3)

// Global interrupt enable. The "memory" clobber is essential: without it the
// compiler may move a store to a variable the ISR reads to after the enable, or
// before the disable, which silently breaks a critical section.
static inline void irq_global_enable(void)  { __asm__ volatile("csrsi mstatus, 8" ::: "memory"); }
static inline void irq_global_disable(void) { __asm__ volatile("csrci mstatus, 8" ::: "memory"); }

// Critical section that nests: save the old MIE, clear it, restore it later.
//   uint32_t s = irq_save();  ...touch shared state...  irq_restore(s);
// One instruction each way (csrrci returns the old mstatus atomically).
static inline uint32_t irq_save(void) {
    uint32_t s;
    __asm__ volatile("csrrci %0, mstatus, 8" : "=r"(s) :: "memory");
    return s & MSTATUS_MIE;
}
static inline void irq_restore(uint32_t s) {
    if (s) __asm__ volatile("csrsi mstatus, 8" ::: "memory");
}

static inline uint32_t cycles(void) { return csr_read(mcycle); }

// Full 64-bit cycle count. mcycle and mcycleh are two separate reads, so a
// carry out of the low word can happen between them. Read high, low, high
// again; if the two highs differ the low word wrapped, so try again.
static inline uint64_t cycles64(void) {
    uint32_t hi, lo, hi2;
    do {
        hi  = csr_read(mcycleh);
        lo  = csr_read(mcycle);
        hi2 = csr_read(mcycleh);
    } while (hi != hi2);
    return ((uint64_t)hi << 32) | lo;
}

static inline void wfi(void) { __asm__ volatile("wfi" ::: "memory"); }

#endif
