// rtos_drv.h — the OnionSoC drivers, made task-friendly
//
// The driver layer (sw/drivers) knows nothing about an RTOS: its asynchronous
// calls start a transfer and report completion through a callback that runs in
// the interrupt. This file adds the RTOS half, without changing the drivers:
//
//   caller task                         interrupt (level 2-3)
//   -----------                         ---------------------
//   take the bus mutex
//   start the async transfer  ------->  ... hardware works, ISR steps the FSM ...
//   block on a task notification        callback: vTaskNotifyGiveFromISR(caller)
//         (CPU runs other tasks           portYIELD_FROM_ISR -> pend the switch
//          or sleeps)
//   <---- woken, status in hand
//   give the mutex
//
// Why a task notification and not a semaphore: one waiter per transfer is known
// in advance, and a notification is a field in the waiting task's TCB, so the
// "give" from the ISR is a few loads and stores with no queue object at all
// (docs/rtos/RESULTS.md measures both). Index 1 of the notification array is
// reserved for these waits, so an application can still use index 0 freely.
//
// The mutex makes each bus safe to share between tasks, with priority
// inheritance: a high-priority task waiting for the I2C bus lends its priority to
// the low-priority task that holds it, so a medium task can't starve both.
#ifndef RTOS_DRV_H
#define RTOS_DRV_H
#include <stdint.h>
#include <stddef.h>
#include "FreeRTOS.h"
#include "drivers.h"

#define RTOS_DRV_NOTIFY_INDEX 1

// Interrupt levels the RTOS build uses (all at or below configKERNEL_MAX_LEVEL)
#define RTOS_LVL_DMA   2u
#define RTOS_LVL_UART  3u
#define RTOS_LVL_I2C   3u
#define RTOS_LVL_SPI   3u
#define RTOS_LVL_GPIO  3u

// Call once, before the scheduler starts: creates the mutexes and attaches the
// UART (interrupt RX + TX at `baud`), DMA and I2C interrupts.
drv_err_t rtos_drv_init(uint32_t baud, uint32_t i2c_hz);

// UART. getc blocks (no CPU use) until a byte arrives or `timeout` ticks pass.
int    rtos_uart_getc(TickType_t timeout);           // -1 on timeout
size_t rtos_uart_write(const void *buf, size_t n);   // whole buffer, thread-safe
void   rtos_uart_puts(const char *s);
int    rtos_printf(const char *fmt, ...);            // to the UART, thread-safe

// Bus transfers: block the calling task until the hardware is done.
drv_err_t rtos_i2c_transfer(uint8_t addr7, const uint8_t *w, size_t nw, uint8_t *r, size_t nr);
drv_err_t rtos_spi_xfer(const uint8_t *tx, uint8_t *rx, size_t n);
drv_err_t rtos_dma_memcpy(unsigned ch, void *dst, const void *src, size_t n);

// GPIO: block until a rising/falling edge (as configured in GPIO) on `pin`.
drv_err_t rtos_gpio_wait(unsigned pin, TickType_t timeout);

#endif
