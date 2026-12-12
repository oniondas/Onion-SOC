// dma.c — DMA driver (see dma.h)
#include "dma.h"
#include "irq.h"
#include "cache.h"

static struct {
    drv_cb_t cb;
    void *arg;
    uint8_t invalidate;          // FENCE.I after completion (cached destination)
    volatile uint8_t active;     // an interrupt-driven transfer is running
} chan[DMA_CHANNELS];

drv_err_t dma_start(unsigned ch, const volatile void *src, volatile void *dst, uint32_t count, uint32_t ctrl) {
    if (ch >= DMA_CHANNELS || count == 0 || count > DMA_MAX_COUNT) return DRV_EINVAL;
    if (DMA_STATUS(ch) & DMA_ST_BUSY) return DRV_EBUSY;
    DMA_STATUS(ch) = DMA_ST_DONE | DMA_ST_ERR;   // clear the previous result
    DMA_SRC(ch) = (uint32_t)src;
    DMA_DST(ch) = (uint32_t)dst;
    DMA_COUNT(ch) = count;
    DMA_CTRL(ch) = (ctrl & ~DMA_IRQ) | DMA_START;
    return DRV_OK;
}

drv_err_t dma_wait(unsigned ch) {
    uint32_t st;
    while ((st = DMA_STATUS(ch)) & DMA_ST_BUSY) { }
    DMA_STATUS(ch) = DMA_ST_DONE | DMA_ST_ERR;
    return (st & DMA_ST_ERR) ? DRV_EBUS : DRV_OK;
}

// Element size from alignment: the low bits of (src | dst | n) tell us the
// largest power of two that divides all three.
static unsigned pick_size(uint32_t s, uint32_t d, uint32_t n) {
    uint32_t a = s | d | n;
    return (a & 3u) == 0 ? DMA_WORD : (a & 1u) == 0 ? DMA_HALF : DMA_BYTE;
}

static uint32_t copy_ctrl(unsigned sz) { return DMA_SSIZE(sz) | DMA_DSIZE(sz) | DMA_SINC | DMA_DINC; }

drv_err_t dma_memcpy(void *dst, const void *src, size_t n) {
    if (n == 0) return DRV_OK;
    unsigned sz = pick_size((uint32_t)src, (uint32_t)dst, n);
    uint32_t count = n >> sz;
    if (count > DMA_MAX_COUNT) return DRV_EINVAL;
    int cached = is_cacheable(src) || is_cacheable(dst);
    if (cached) dcache_clean();          // src reaches SRAM; dst has no dirty lines left
    drv_err_t e = dma_start(0, src, dst, count, copy_ctrl(sz));
    if (e) return e;
    e = dma_wait(0);
    if (is_cacheable(dst)) dcache_invalidate();   // drop stale copies of dst
    return e;
}

static void dma_isr(void) {
    for (unsigned ch = 0; ch < DMA_CHANNELS; ch++) {
        uint32_t st = DMA_STATUS(ch);
        if (!chan[ch].active || !(st & (DMA_ST_DONE | DMA_ST_ERR))) continue;
        DMA_STATUS(ch) = st & (DMA_ST_DONE | DMA_ST_ERR);   // clears this channel's level
        chan[ch].active = 0;
        if (chan[ch].invalidate) dcache_invalidate();
        drv_cb_t cb = chan[ch].cb;
        if (cb) cb(chan[ch].arg, (st & DMA_ST_ERR) ? DRV_EBUS : DRV_OK);
    }
}

static int dma_irq_ready;

// Attach the DMA interrupt now. The async calls would do it on first use, but
// irq_attach() runs FENCE.I (the vector-table rule), which also empties the
// I-cache: a few hundred cycles that would land inside the first transfer.
// Time-critical code calls dma_init() once at start-up instead.
drv_err_t dma_init(unsigned level) {
    drv_err_t e = irq_attach(CLIC_ID_DMA, dma_isr, level, IRQ_LEVEL);
    dma_irq_ready = e == DRV_OK;
    return e;
}

static drv_err_t go_async(unsigned ch, const volatile void *src, volatile void *dst, uint32_t count,
                          uint32_t ctrl, drv_cb_t cb, void *arg, int invalidate) {
    if (ch >= DMA_CHANNELS || count == 0 || count > DMA_MAX_COUNT) return DRV_EINVAL;
    if (DMA_STATUS(ch) & DMA_ST_BUSY) return DRV_EBUSY;
    if (!dma_irq_ready) {
        drv_err_t e = irq_attach(CLIC_ID_DMA, dma_isr, 2, IRQ_LEVEL);
        if (e) return e;
        dma_irq_ready = 1;
    }
    chan[ch].cb = cb;
    chan[ch].arg = arg;
    chan[ch].invalidate = (uint8_t)invalidate;
    chan[ch].active = 1;
    DMA_STATUS(ch) = DMA_ST_DONE | DMA_ST_ERR;
    DMA_SRC(ch) = (uint32_t)src;
    DMA_DST(ch) = (uint32_t)dst;
    DMA_COUNT(ch) = count;
    DMA_CTRL(ch) = ctrl | DMA_IRQ | DMA_START;
    return DRV_OK;
}

drv_err_t dma_start_async(unsigned ch, const volatile void *src, volatile void *dst, uint32_t count,
                          uint32_t ctrl, drv_cb_t cb, void *arg) {
    return go_async(ch, src, dst, count, ctrl, cb, arg, 0);
}

drv_err_t dma_memcpy_async(unsigned ch, void *dst, const void *src, size_t n, drv_cb_t cb, void *arg) {
    if (ch >= DMA_CHANNELS || n == 0) return DRV_EINVAL;
    unsigned sz = pick_size((uint32_t)src, (uint32_t)dst, n);
    if ((n >> sz) > DMA_MAX_COUNT) return DRV_EINVAL;
    if (is_cacheable(src) || is_cacheable(dst)) dcache_clean();
    return go_async(ch, src, dst, n >> sz, copy_ctrl(sz), cb, arg, is_cacheable(dst));
}
