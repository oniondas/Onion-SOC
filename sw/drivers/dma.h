// dma.h — two-channel DMA engine (rtl/periph/dma.sv, docs/v2/dma.md)
//
// What it does: copies COUNT elements from SRC to DST. Each side has its own
// element size (byte/half/word) and may increment or stay fixed, so one channel
// can copy memory to memory, memory to a peripheral data register, or convert
// an int16 array to one-int16-per-word (the accelerator's layout) on the fly.
// It moves up to 16 elements per AXI burst and alternates channels per block.
//
// What it does NOT do: there is no request line from the peripherals. The DMA
// cannot wait for "UART FIFO has room" or "SPI byte done"; it writes as fast as
// the bus allows. So a peripheral transfer is only safe when the peripheral can
// absorb the whole block at once. The UART driver uses exactly that: its TX FIFO
// is 16 deep and the TX-empty interrupt means "16 free slots", so it hands the
// DMA 16 bytes per interrupt. SPI has no FIFO, so SPI cannot use the DMA at all.
//
// Cache coherence (the DMA does not see the write-back D-cache): see cache.h.
// dma_memcpy*() do the maintenance; dma_start() does none (raw access).
#ifndef DRV_DMA_H
#define DRV_DMA_H
#include <stdint.h>
#include "drv_common.h"

#define DMA_CHANNELS 2
#define DMA_MAX_COUNT 65535u
#define DMA_BYTE 0u
#define DMA_HALF 1u
#define DMA_WORD 2u

// Attach the DMA interrupt (level 0..7). Optional; see dma.c for why to call it.
drv_err_t dma_init(unsigned level);

// Raw start: ctrl = DMA_SSIZE()|DMA_DSIZE()|DMA_SINC|DMA_DINC|DMA_SEXT from soc.h.
drv_err_t dma_start(unsigned ch, const volatile void *src, volatile void *dst, uint32_t count, uint32_t ctrl);
static inline int dma_busy(unsigned ch) { return DMA_STATUS(ch) & DMA_ST_BUSY; }
drv_err_t dma_wait(unsigned ch);                 // spin until idle; clears DONE/ERR

// memcpy by DMA with cache maintenance. Picks the widest element size that the
// alignment of src, dst and n allows. Blocking version uses channel 0.
drv_err_t dma_memcpy(void *dst, const void *src, size_t n);
// Asynchronous: returns at once; cb(arg, status) runs in the DMA interrupt after
// the copy is done and the D-cache has been invalidated.
drv_err_t dma_memcpy_async(unsigned ch, void *dst, const void *src, size_t n, drv_cb_t cb, void *arg);
// Raw start with a completion interrupt and no cache maintenance.
drv_err_t dma_start_async(unsigned ch, const volatile void *src, volatile void *dst, uint32_t count,
                          uint32_t ctrl, drv_cb_t cb, void *arg);

static inline int is_cacheable(const volatile void *p) { return ((uint32_t)p >> 28) <= 1u; }

#endif
