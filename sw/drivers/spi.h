// spi.h — SPI master driver (modes 0-3, 8-bit frames, MSB or LSB first)
//
// Hardware (rtl/periph/spi.sv): one byte at a time, no FIFO. Writing DATA starts
// a frame and clears DONE; DONE (sticky) sets when the 8th bit is in, and DATA
// then reads the received byte. Interrupt (CLIC ID 18) = IRQ_EN and DONE.
//
// Clock maths
//   SCK half-period = CLKDIV + 1 clocks, so f_sck = f_clk / (2 (CLKDIV + 1))
//   CLKDIV = ceil(f_clk / (2 f_max)) - 1     (round UP the divisor so the
//                                            clock never exceeds the device's limit)
//   CLKDIV >= 2 is required: MISO passes a 2-flop synchroniser, and the slave
//   changes MISO half a period before we sample it, so the half period must be
//   at least 3 clocks. Fastest SCK = f_clk / 6 (16.7 MHz at 100 MHz).
//   A byte takes 16 half periods plus one more before DONE:
//   about 17 (CLKDIV + 1) clocks of bus time, plus software overhead.
//
// Modes: mode = 2*CPOL + CPHA. Note the register is the other way round
// (CTRL[0] = CPOL, CTRL[1] = CPHA); spi_config() swaps them. CPOL is the idle level of SCK; CPHA = 0 samples on the
// first (leading) edge, CPHA = 1 on the second. Mode 0 = (0,0) is what most
// flash chips and sensors use.
//
// No DMA: the DMA has no request line (dma.h) and SPI has no FIFO to absorb a
// block, so the async API is interrupt-driven, one interrupt per byte.
#ifndef DRV_SPI_H
#define DRV_SPI_H
#include <stdint.h>
#include <stddef.h>
#include "drv_common.h"

#define SPI_MODE0 0u
#define SPI_MODE1 1u
#define SPI_MODE2 2u
#define SPI_MODE3 3u
#define SPI_LSB_FIRST 4u

drv_err_t spi_config(uint32_t max_hz, unsigned mode_flags, uint32_t *actual_hz);
static inline void spi_select(void)   { SPI_CS = 0; }
static inline void spi_deselect(void) { SPI_CS = 1; }

uint8_t spi_xfer_byte(uint8_t b);
// Full duplex: tx may be NULL (sends 0xFF), rx may be NULL (discards).
void spi_xfer(const uint8_t *tx, uint8_t *rx, size_t n);
// Interrupt-driven: returns at once, cb(arg, DRV_OK) runs in the ISR when done.
drv_err_t spi_xfer_async(const uint8_t *tx, uint8_t *rx, size_t n, drv_cb_t cb, void *arg, unsigned level);
int spi_async_busy(void);

#endif
