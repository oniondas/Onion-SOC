// uart.h — UART driver: polled, interrupt-driven (ring buffers) and DMA-fed TX
//
// Hardware (rtl/periph/uart.sv): 8N1, 16-byte TX and RX FIFOs, one bit lasts
// BAUDDIV+1 clocks, RX samples each bit in its middle. Interrupt (CLIC ID 16) =
//   (RX_IRQ_EN and RX FIFO not empty)  or  (TX_IRQ_EN and TX FIFO empty and idle)
//
// Baud maths
//   BAUDDIV = round(f_clk / baud) - 1
//   actual  = f_clk / (BAUDDIV + 1)
//   error   = (actual - baud) / baud
//   8N1 tolerates about +-2 % per side: the receiver resyncs on each start bit
//   and samples bit 9 (stop) 9.5 bit-times later, so a total mismatch of half a
//   bit over 9.5 bits = 5.3 % between the two ends, split between both, is the
//   limit. Examples at 100 MHz: 115 200 -> 867 (+0.006 %); 1 Mbaud -> 99 (0 %).
//   At 71.43 MHz: 115 200 -> 619 (+0.006 %). uart_config() refuses > 2 %.
//
// Three ways to move data, which the benchmarks compare:
//   polled  : the CPU writes each byte when the FIFO has room / reads when valid.
//             Simple; the CPU is busy for the whole transfer at line rate.
//   IRQ     : uart_write() copies into a 256-byte TX ring and returns; the ISR
//             refills the FIFO 16 bytes at a time when it runs empty. The RX ISR
//             drains the FIFO into the RX ring, so the main loop can be busy for
//             (ring + FIFO) byte times without losing data.
//   DMA TX  : the ISR hands the DMA 16 bytes per TX-empty interrupt instead of
//             storing them itself (the DMA has no flow control, see dma.h, so 16
//             is the most that is safe: the FIFO is empty when the interrupt fires).
#ifndef DRV_UART_H
#define DRV_UART_H
#include <stdint.h>
#include <stddef.h>
#include "drv_common.h"

#define UART_RX_IRQ   1u      // receive into the RX ring by interrupt
#define UART_TX_IRQ   2u      // transmit from the TX ring by interrupt
#define UART_RING     256u    // ring size (power of two)

typedef struct {
    uint32_t rx_overrun;      // bytes the hardware FIFO dropped (RX FIFO full)
    uint32_t rx_dropped;      // bytes the ISR dropped (RX ring full)
    uint32_t irqs;            // UART interrupts served
} uart_stats_t;

extern uart_stats_t uart_stats;

drv_err_t uart_config(uint32_t baud, unsigned flags, unsigned irq_level);
int32_t   uart_baud_error_ppm(void);
uint32_t  uart_bauddiv(void);

void   uart_write_byte(uint8_t b);                 // waits for room
size_t uart_write(const void *buf, size_t n);      // returns when all bytes are queued
int    uart_read_byte(void);                       // -1 if nothing received
size_t uart_read(void *buf, size_t n);             // non-blocking, returns bytes read
size_t uart_rx_available(void);
void   uart_flush(void);                           // wait until the last stop bit has left
int    uart_tx_idle(void);

// Interrupt mode: cb(arg, DRV_OK) runs in the ISR each time the TX ring, FIFO
// and shifter have all run empty (the last stop bit has left the pin).
void uart_on_tx_complete(drv_cb_t cb, void *arg);

// Interrupt mode: cb(arg, DRV_OK) runs in the UART interrupt after it has moved
// one or more received bytes into the RX ring. An RTOS uses it to wake the task
// that reads the UART instead of making it poll (Onionsoc-FreeRTOS: lib/rtos_drv.c).
void uart_on_rx(drv_cb_t cb, void *arg);

// console.c: printf's output goes to this function instead, when it is set.
extern void (*console_redirect)(char);

// DMA-fed transmit of a buffer that stays valid until cb runs. Uses DMA channel
// 1 and the TX-empty interrupt; while it runs, uart_write() must not be used.
drv_err_t uart_write_dma(const void *buf, size_t n, drv_cb_t cb, void *arg);

#endif
