// irq.c — CLIC setup and handler registration (see irq.h for the model)
#include "irq.h"
#include "cache.h"

// The table must be 64-byte aligned: mtvt ignores its low 6 bits.
__attribute__((aligned(64))) irq_handler_t irq_vector_table[IRQ_NUM];
volatile uint32_t irq_entry_count;

extern void irq_common_entry(void);     // irq_entry.S, 64-byte aligned

static void irq_unhandled(void) {
    // An interrupt fired with no handler. Its source is still asserted (level) or
    // was acknowledged (edge); disable the claimed ID so it cannot storm.
    uint32_t id = csr_read(mcause) & 0xFFFu;
    CLIC_IE(id) = 0;
}

void irq_init(void) {
    irq_global_disable();
    for (unsigned i = 0; i < IRQ_NUM; i++) {
        CLIC_IE(i) = 0;
        CLIC_ATTR(i) = 0;
        CLIC_IP(i) = 0;
        CLIC_CTL(i) = 0;
        irq_vector_table[i] = irq_unhandled;
    }
    CLIC_CFG = 8;                           // mnlbits = 8: all ctl bits are level
    icache_sync();                          // table visible to the fetch path
    csr_write(0x307, (uint32_t)irq_vector_table);
    csr_write(0x347, 0);                    // no threshold
    // mtvec[1:0] = 3 selects CLIC mode; the base is the common entry.
    csr_write(mtvec, (uint32_t)irq_common_entry | 3u);
}

static drv_err_t attach(unsigned id, irq_handler_t fn, unsigned level, unsigned attr) {
    if (id >= IRQ_NUM || level > 7) return DRV_EINVAL;
    CLIC_IE(id) = 0;                        // never change an entry that can fire
    CLIC_ATTR(id) = (uint8_t)attr;
    CLIC_IP(id) = 0;                        // drop a stale edge
    CLIC_CTL(id) = (uint8_t)(level << 5);
    irq_vector_table[id] = fn;
    icache_sync();                          // the FENCE.I rule (irq.h)
    CLIC_IE(id) = 1;
    return DRV_OK;
}

drv_err_t irq_attach(unsigned id, irq_handler_t fn, unsigned level, unsigned flags) {
    return attach(id, fn, level, flags & (IRQ_EDGE | IRQ_NEG));
}

drv_err_t irq_attach_vectored(unsigned id, irq_handler_t isr, unsigned level, unsigned flags) {
    return attach(id, isr, level, (flags & (IRQ_EDGE | IRQ_NEG)) | CLIC_ATTR_SHV);
}

void irq_detach(unsigned id) {
    if (id >= IRQ_NUM) return;
    CLIC_IE(id) = 0;
    irq_vector_table[id] = irq_unhandled;
    icache_sync();
}

__attribute__((weak)) uint32_t exc_handler(uint32_t mcause, uint32_t mepc) {
    // Last resort: report on the simulator console and stop. Firmware that can
    // recover (e.g. emulate an instruction) overrides this.
    static const char hex[] = "0123456789abcdef";
    const char *msg = "\n*** exception mcause=";
    while (*msg) SIM_PUTC = (uint8_t)*msg++;
    for (int i = 28; i >= 0; i -= 4) SIM_PUTC = (uint8_t)hex[(mcause >> i) & 15];
    msg = " mepc=";
    while (*msg) SIM_PUTC = (uint8_t)*msg++;
    for (int i = 28; i >= 0; i -= 4) SIM_PUTC = (uint8_t)hex[(mepc >> i) & 15];
    SIM_PUTC = '\n';
    sim_exit(0x7E);
    return mepc;
}
