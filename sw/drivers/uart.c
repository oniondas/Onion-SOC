// uart.c — UART driver (see uart.h for the maths and the three modes)
#include "uart.h"
#include "ringbuf.h"
#include "irq.h"
#include "dma.h"
#include "cache.h"
#include "csr.h"

#define CTRL_TX_EN  (1u << 0)
#define CTRL_RX_EN  (1u << 1)
#define CTRL_RX_IRQ (1u << 2)
#define CTRL_TX_IRQ (1u << 3)
#define UART_FIFO   16u

uart_stats_t uart_stats;
static uint8_t rx_store[UART_RING], tx_store[UART_RING];
static ringbuf_t rx_rb, tx_rb;
static unsigned mode;
static uint32_t div_q, baud_q;
// Shadow of CTRL. The main code and the ISR both switch the TX interrupt on and
// off; keeping the value in RAM and changing it with interrupts masked avoids a
// lost update, and saves an uncached bus read per change.
static volatile uint32_t ctrl_shadow;
// DMA-fed transmit state
static const uint8_t *dma_ptr;
static volatile uint32_t dma_left;
static drv_cb_t dma_cb;
static void *dma_arg;
static drv_cb_t txc_cb;                 // "transmission complete" callback (IRQ mode)
static void *txc_arg;
static drv_cb_t rxd_cb;                 // "bytes received" callback (IRQ mode)
static void *rxd_arg;

void uart_on_tx_complete(drv_cb_t cb, void *arg) { txc_cb = cb; txc_arg = arg; }
void uart_on_rx(drv_cb_t cb, void *arg) { rxd_cb = cb; rxd_arg = arg; }

static inline void ctrl_write(uint32_t v) { ctrl_shadow = v; UART_CTRL = v; }

static void uart_isr(void) {
    uart_stats.irqs++;
    // RX: one load per byte; bit 31 set means the FIFO was empty.
    int got = 0;
    for (;;) {
        uint32_t v = UART_RXDATA;
        if (v & 0x80000000u) break;
        if (!rb_put(&rx_rb, (uint8_t)v)) uart_stats.rx_dropped++;
        got = 1;
    }
    if (got && rxd_cb) rxd_cb(rxd_arg, DRV_OK);     // e.g. wake an RTOS task
    // TX: the interrupt only fires with the FIFO empty and the shifter idle, so
    // there are 16 free slots and no need to read STATUS before each store.
    if ((ctrl_shadow & CTRL_TX_IRQ) && (UART_STATUS & UART_ST_TXEMPTY)) {
        if (dma_left) {
            uint32_t n = dma_left < UART_FIFO ? dma_left : UART_FIFO;
            // byte elements, incrementing source, fixed destination = TXDATA
            if (dma_start(1, dma_ptr, &UART_TXDATA, n, DMA_SSIZE(DMA_BYTE) | DMA_DSIZE(DMA_BYTE) | DMA_SINC))
                return;                                 // previous block still in flight
            dma_ptr += n;
            dma_left -= n;
            // The interrupt is a level that stays high until the first byte lands
            // in the FIFO; leaving now would re-enter at once. The DMA's first
            // write arrives a few cycles after the start, so wait for it here.
            while (UART_STATUS & UART_ST_TXEMPTY) { }
        } else if (dma_cb) {
            drv_cb_t cb = dma_cb;
            dma_cb = 0;
            // Bytes queued with uart_write()/printf while the DMA was feeding the
            // FIFO wait in the ring. Keep the interrupt on for them (it re-enters
            // at once, the FIFO being empty, and the ring branch below sends
            // them); switching it off here would strand them, and the next
            // uart_flush() would wait forever. Found on the Arty, where printf
            // shares this UART; the simulation's console did not.
            if (rb_empty(&tx_rb)) ctrl_write(ctrl_shadow & ~CTRL_TX_IRQ);
            cb(dma_arg, DRV_OK);
        } else if (rb_empty(&tx_rb)) {
            // FIFO empty, shifter idle and nothing queued: the transfer is
            // complete. Only now switch the interrupt off. Switching it off as
            // soon as the ring empties would leave up to 16 bytes still shifting
            // out with no interrupt to mark the end, and a caller sleeping in
            // PMU_WAIT_UNTIL(uart_tx_idle()) would never wake up.
            ctrl_write(ctrl_shadow & ~CTRL_TX_IRQ);
            if (txc_cb) txc_cb(txc_arg, DRV_OK);
        } else {
            uint32_t n = rb_used(&tx_rb);
            if (n > UART_FIFO) n = UART_FIFO;
            while (n--) UART_TXDATA = (uint8_t)rb_get(&tx_rb);
        }
    }
}

drv_err_t uart_config(uint32_t baud, unsigned flags, unsigned irq_level) {
    if (baud == 0 || baud > SOC_CLK_HZ / 2) return DRV_EINVAL;
    uint32_t div = DIV_ROUND(SOC_CLK_HZ, baud) - 1u;
    if (div > 0xFFFF) return DRV_EINVAL;
    div_q = div;
    baud_q = baud;
    int32_t e = uart_baud_error_ppm();
    if (e > 20000 || e < -20000) return DRV_EINVAL;     // > 2 %: frames would break
    uart_flush();                                       // never change the rate mid-byte
    UART_BAUDDIV = div;
    mode = flags;
    rb_init(&rx_rb, rx_store, UART_RING);
    rb_init(&tx_rb, tx_store, UART_RING);
    UART_STATUS = 1u << 4;                              // clear a stale overrun
    while (!(UART_RXDATA & 0x80000000u)) { }            // empty the RX FIFO
    ctrl_write(CTRL_TX_EN | CTRL_RX_EN | ((flags & UART_RX_IRQ) ? CTRL_RX_IRQ : 0));
    if (flags & (UART_RX_IRQ | UART_TX_IRQ))
        return irq_attach(CLIC_ID_UART, uart_isr, irq_level, IRQ_LEVEL);
    irq_disable(CLIC_ID_UART);
    return DRV_OK;
}

uint32_t uart_bauddiv(void) { return div_q; }

int32_t uart_baud_error_ppm(void) {
    // error = (actual - wanted) / wanted = (f - baud (div+1)) / (baud (div+1)),
    // after multiplying top and bottom by (div+1). In 32-bit integers only: a
    // 64-bit division would pull 2.5 KB of libgcc (__divdi3) into every image.
    //   d = f - baud (div+1)      |d| < baud, so d * 100 fits in 32 bits
    //   ppm = d * 1e6 / B = (d * 100) / (B / 10^4),  B = baud (div+1) ~ f
    // B / 10^4 is ~10 000 at 100 MHz, so the result is good to about 0.01 %.
    uint32_t b = baud_q * (div_q + 1u);
    int32_t d = (int32_t)(SOC_CLK_HZ - b);
    return d * 100 / (int32_t)(b / 10000u);
}

void uart_write_byte(uint8_t b) {
    if (mode & UART_TX_IRQ) {
        while (!rb_put(&tx_rb, b)) { }                  // ring full: the ISR drains it
        if (!(ctrl_shadow & CTRL_TX_IRQ)) {
            uint32_t s = irq_save();
            ctrl_write(ctrl_shadow | CTRL_TX_IRQ);      // fires at once if the FIFO is idle
            irq_restore(s);
        }
    } else {
        while (UART_STATUS & UART_ST_TXFULL) { }
        UART_TXDATA = b;
    }
}

size_t uart_write(const void *buf, size_t n) {
    const uint8_t *p = buf;
    if (!(mode & UART_TX_IRQ)) {
        // Polled fast path: one STATUS read per 16 bytes when the FIFO is empty.
        size_t left = n;
        while (left) {
            while (!(UART_STATUS & UART_ST_TXEMPTY)) { }
            uint32_t k = left < UART_FIFO ? left : UART_FIFO;
            left -= k;
            while (k--) UART_TXDATA = *p++;
        }
        return n;
    }
    for (size_t i = 0; i < n; i++) {
        while (!rb_put(&tx_rb, p[i])) {
            // Ring full. Make sure the ISR is draining it, then wait.
            if (!(ctrl_shadow & CTRL_TX_IRQ)) {
                uint32_t s = irq_save();
                ctrl_write(ctrl_shadow | CTRL_TX_IRQ);
                irq_restore(s);
            }
        }
    }
    if (!(ctrl_shadow & CTRL_TX_IRQ)) {
        uint32_t s = irq_save();
        ctrl_write(ctrl_shadow | CTRL_TX_IRQ);
        irq_restore(s);
    }
    return n;
}

int uart_read_byte(void) {
    if (mode & UART_RX_IRQ) return rb_get(&rx_rb);
    uint32_t v = UART_RXDATA;
    return (v & 0x80000000u) ? -1 : (int)(v & 0xFF);
}

size_t uart_read(void *buf, size_t n) {
    uint8_t *p = buf;
    size_t k = 0;
    while (k < n) {
        int c = uart_read_byte();
        if (c < 0) break;
        p[k++] = (uint8_t)c;
    }
    return k;
}

size_t uart_rx_available(void) {
    if (mode & UART_RX_IRQ) return rb_used(&rx_rb);
    return (UART_STATUS & UART_ST_RXVALID) ? 1u : 0u;
}

int uart_tx_idle(void) {
    // Interrupt mode: the TX interrupt stays on until the last stop bit has
    // left (see the ISR), so the shadow bit alone answers the question with a
    // RAM read instead of an uncached bus read.
    if (ctrl_shadow & CTRL_TX_IRQ) return 0;
    return rb_empty(&tx_rb) && !dma_left && !dma_cb &&
           (UART_STATUS & (UART_ST_TXEMPTY | UART_ST_TXBUSY)) == UART_ST_TXEMPTY;
}

void uart_flush(void) {
    while (!uart_tx_idle()) { }
    if (UART_STATUS & (1u << 4)) { uart_stats.rx_overrun++; UART_STATUS = 1u << 4; }
}

drv_err_t uart_write_dma(const void *buf, size_t n, drv_cb_t cb, void *arg) {
    if (n == 0) return DRV_EINVAL;
    if (dma_left || dma_cb || !rb_empty(&tx_rb)) return DRV_EBUSY;
    if (!CLIC_IE(CLIC_ID_UART)) {
        drv_err_t e = irq_attach(CLIC_ID_UART, uart_isr, 1, IRQ_LEVEL);
        if (e) return e;
    }
    if (is_cacheable(buf)) dcache_clean();              // the DMA reads SRAM, not the cache
    dma_ptr = buf;
    dma_cb = cb;
    dma_arg = arg;
    dma_left = n;
    uint32_t s = irq_save();
    ctrl_write(ctrl_shadow | CTRL_TX_IRQ);
    irq_restore(s);
    return DRV_OK;
}
