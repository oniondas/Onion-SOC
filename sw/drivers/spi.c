// spi.c — SPI master driver (see spi.h for the clock maths)
#include "spi.h"
#include "irq.h"

#define CTRL_IRQ (1u << 2)
#define ST_DONE  (1u << 1)

static uint32_t ctrl_q;
static const uint8_t *a_tx;
static uint8_t *a_rx;
static volatile size_t a_left;
static size_t a_idx;
static drv_cb_t a_cb;
static void *a_arg;

drv_err_t spi_config(uint32_t max_hz, unsigned mode_flags, uint32_t *actual_hz) {
    if (max_hz == 0) return DRV_EINVAL;
    uint32_t div = DIV_CEIL(SOC_CLK_HZ, 2u * max_hz) - 1u;
    if (div < 2) div = 2;                 // synchroniser limit, see spi.h
    if (div > 0xFFFF) return DRV_EINVAL;
    // Mode number = 2*CPOL + CPHA (the usual convention), but the register has
    // CPOL in bit 0 and CPHA in bit 1, so the two bits swap places here.
    ctrl_q = ((mode_flags >> 1) & 1u) | ((mode_flags & 1u) << 1) | ((mode_flags & SPI_LSB_FIRST) ? (1u << 3) : 0);
    SPI_CS = 1;
    SPI_CLKDIV = div;
    SPI_CTRL = ctrl_q;
    if (actual_hz) *actual_hz = SOC_CLK_HZ / (2u * (div + 1u));
    return DRV_OK;
}

uint8_t spi_xfer_byte(uint8_t b) {
    SPI_DATA = b;                          // starts the frame, clears DONE
    while (!(SPI_STATUS & ST_DONE)) { }
    return (uint8_t)SPI_DATA;
}

void spi_xfer(const uint8_t *tx, uint8_t *rx, size_t n) {
    for (size_t i = 0; i < n; i++) {
        uint8_t r = spi_xfer_byte(tx ? tx[i] : 0xFF);
        if (rx) rx[i] = r;
    }
}

// One interrupt per byte: read what came in, send the next one. Writing DATA
// clears DONE, which drops the (level) interrupt.
static void spi_isr(void) {
    uint8_t r = (uint8_t)SPI_DATA;
    if (a_rx) a_rx[a_idx] = r;
    a_idx++;
    if (--a_left) {
        SPI_DATA = a_tx ? a_tx[a_idx] : 0xFF;
    } else {
        SPI_CTRL = ctrl_q;                 // IRQ off; DONE stays set, harmless
        if (a_cb) a_cb(a_arg, DRV_OK);
    }
}

drv_err_t spi_xfer_async(const uint8_t *tx, uint8_t *rx, size_t n, drv_cb_t cb, void *arg, unsigned level) {
    if (n == 0) return DRV_EINVAL;
    if (a_left) return DRV_EBUSY;
    if (!CLIC_IE(CLIC_ID_SPI)) {
        drv_err_t e = irq_attach(CLIC_ID_SPI, spi_isr, level, IRQ_LEVEL);
        if (e) return e;
    }
    a_tx = tx; a_rx = rx; a_idx = 0; a_left = n; a_cb = cb; a_arg = arg;
    // CTRL is ignored while a frame is running, so enable the interrupt first,
    // after clearing a stale DONE (W1C) so it cannot fire early; then start.
    SPI_STATUS = ST_DONE;
    SPI_CTRL = ctrl_q | CTRL_IRQ;
    SPI_DATA = tx ? tx[0] : 0xFF;
    return DRV_OK;
}

int spi_async_busy(void) { return a_left != 0; }
