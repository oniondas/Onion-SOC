// rtos_drv.c — RTOS wrappers around the driver layer (see rtos_drv.h)
#include <stdarg.h>
#include "rtos_drv.h"
#include "task.h"
#include "semphr.h"
#include "lib.h"

static SemaphoreHandle_t uart_mtx, uart_txdone, i2c_mtx, spi_mtx, dma_mtx[DMA_CHANNELS];
static TaskHandle_t volatile uart_reader;
static TaskHandle_t volatile gpio_waiter[32];

// One completion record per in-flight transfer, on the caller's stack.
typedef struct { TaskHandle_t task; volatile drv_err_t status; } wait_t;

// Driver callback (runs in the interrupt): record the status, wake the caller.
static void wake_cb(void *arg, drv_err_t status) {
    wait_t *w = arg;
    BaseType_t hpw = pdFALSE;
    w->status = status;
    vTaskNotifyGiveIndexedFromISR(w->task, RTOS_DRV_NOTIFY_INDEX, &hpw);
    portYIELD_FROM_ISR(hpw);
}

static drv_err_t block(wait_t *w) {
    ulTaskNotifyTakeIndexed(RTOS_DRV_NOTIFY_INDEX, pdTRUE, portMAX_DELAY);
    return w->status;
}

// ------------------------------------------------------------------ UART
static void uart_rx_cb(void *arg, drv_err_t s) {
    (void)arg; (void)s;
    TaskHandle_t t = uart_reader;
    if (!t) return;
    BaseType_t hpw = pdFALSE;
    vTaskNotifyGiveIndexedFromISR(t, RTOS_DRV_NOTIFY_INDEX, &hpw);
    portYIELD_FROM_ISR(hpw);
}

static void uart_txc_cb(void *arg, drv_err_t s) {
    (void)arg; (void)s;
    BaseType_t hpw = pdFALSE;
    xSemaphoreGiveFromISR(uart_txdone, &hpw);
    portYIELD_FROM_ISR(hpw);
}

int rtos_uart_getc(TickType_t timeout) {
    // Publish ourselves as the reader BEFORE looking at the ring: a byte that
    // arrives between the look and the wait then leaves a notification behind,
    // and the wait returns at once instead of missing it.
    uart_reader = xTaskGetCurrentTaskHandle();
    for (;;) {
        int c = uart_read_byte();
        if (c >= 0) { uart_reader = NULL; return c; }
        if (!ulTaskNotifyTakeIndexed(RTOS_DRV_NOTIFY_INDEX, pdTRUE, timeout)) {
            uart_reader = NULL;
            return uart_read_byte();          // last look; -1 if still nothing
        }
    }
}

size_t rtos_uart_write(const void *buf, size_t n) {
    // The driver's TX ring holds UART_RING bytes. Queue at most that much, and
    // only into an idle transmitter; while it is busy, block on the driver's
    // "transmission complete" callback instead of spinning on a full ring.
    const uint8_t *p = buf;
    size_t left = n;
    xSemaphoreTake(uart_mtx, portMAX_DELAY);
    while (left) {
        if (!uart_tx_idle()) { xSemaphoreTake(uart_txdone, portMAX_DELAY); continue; }
        xSemaphoreTake(uart_txdone, 0);       // drop a completion nobody waited for
        size_t k = left < UART_RING ? left : UART_RING;
        uart_write(p, k);
        p += k;
        left -= k;
    }
    xSemaphoreGive(uart_mtx);
    return n;
}

void rtos_uart_puts(const char *s) { rtos_uart_write(s, strlen(s)); }

// printf into a buffer, then one rtos_uart_write: one task's line can never be
// interleaved with another's.
static char *pf_p, *pf_end;
static void pf_putc(char c) { if (pf_p < pf_end) *pf_p++ = c; }
int rtos_printf(const char *fmt, ...) {
    static char line[128];
    static SemaphoreHandle_t m;
    if (!m) m = xSemaphoreCreateMutex();
    xSemaphoreTake(m, portMAX_DELAY);
    pf_p = line; pf_end = line + sizeof line;
    va_list ap;
    va_start(ap, fmt);
    // The redirect is global, so no other task may run (and printf to the log)
    // while it is set. Suspending the scheduler leaves interrupts on.
    vTaskSuspendAll();
    console_redirect = pf_putc;
    int r = vprintf_(fmt, ap);
    console_redirect = 0;
    xTaskResumeAll();
    va_end(ap);
    rtos_uart_write(line, (size_t)(pf_p - line));
    xSemaphoreGive(m);
    return r;
}

// ------------------------------------------------------------------ I2C / SPI / DMA
drv_err_t rtos_i2c_transfer(uint8_t addr, const uint8_t *w, size_t nw, uint8_t *r, size_t nr) {
    wait_t wt = { xTaskGetCurrentTaskHandle(), DRV_OK };
    xSemaphoreTake(i2c_mtx, portMAX_DELAY);
    drv_err_t e = i2c_transfer_async(addr, w, nw, r, nr, wake_cb, &wt, RTOS_LVL_I2C);
    if (e == DRV_OK) e = block(&wt);
    xSemaphoreGive(i2c_mtx);
    return e;
}

drv_err_t rtos_spi_xfer(const uint8_t *tx, uint8_t *rx, size_t n) {
    wait_t wt = { xTaskGetCurrentTaskHandle(), DRV_OK };
    xSemaphoreTake(spi_mtx, portMAX_DELAY);
    drv_err_t e = spi_xfer_async(tx, rx, n, wake_cb, &wt, RTOS_LVL_SPI);
    if (e == DRV_OK) e = block(&wt);
    xSemaphoreGive(spi_mtx);
    return e;
}

drv_err_t rtos_dma_memcpy(unsigned ch, void *dst, const void *src, size_t n) {
    if (ch >= DMA_CHANNELS) return DRV_EINVAL;
    wait_t wt = { xTaskGetCurrentTaskHandle(), DRV_OK };
    xSemaphoreTake(dma_mtx[ch], portMAX_DELAY);
    drv_err_t e = dma_memcpy_async(ch, dst, src, n, wake_cb, &wt);
    if (e == DRV_OK) e = block(&wt);
    xSemaphoreGive(dma_mtx[ch]);
    return e;
}

// ------------------------------------------------------------------ GPIO
static void gpio_cb(unsigned pin) {
    TaskHandle_t t = gpio_waiter[pin];
    if (!t) return;
    BaseType_t hpw = pdFALSE;
    vTaskNotifyGiveIndexedFromISR(t, RTOS_DRV_NOTIFY_INDEX, &hpw);
    portYIELD_FROM_ISR(hpw);
}

drv_err_t rtos_gpio_wait(unsigned pin, TickType_t timeout) {
    if (pin > 31) return DRV_EINVAL;
    if (!gpio_waiter[pin]) {
        gpio_waiter[pin] = xTaskGetCurrentTaskHandle();
        drv_err_t e = gpio_irq_attach(pin, gpio_cb, RTOS_LVL_GPIO);
        if (e) return e;
    }
    gpio_waiter[pin] = xTaskGetCurrentTaskHandle();
    return ulTaskNotifyTakeIndexed(RTOS_DRV_NOTIFY_INDEX, pdTRUE, timeout) ? DRV_OK : DRV_ETIMEOUT;
}

// ------------------------------------------------------------------ init
drv_err_t rtos_drv_init(uint32_t baud, uint32_t i2c_hz) {
    uart_mtx = xSemaphoreCreateMutex();
    uart_txdone = xSemaphoreCreateBinary();
    i2c_mtx = xSemaphoreCreateMutex();
    spi_mtx = xSemaphoreCreateMutex();
    for (unsigned c = 0; c < DMA_CHANNELS; c++) dma_mtx[c] = xSemaphoreCreateMutex();
    drv_err_t e = uart_config(baud, UART_RX_IRQ | UART_TX_IRQ, RTOS_LVL_UART);
    if (e) return e;
    uart_on_rx(uart_rx_cb, 0);
    uart_on_tx_complete(uart_txc_cb, 0);
    if ((e = dma_init(RTOS_LVL_DMA))) return e;
    if (i2c_hz && (e = i2c_config(i2c_hz, 0))) return e;
    return DRV_OK;
}
