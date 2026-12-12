// size_drv.c — the same application as size_raw.c, through the drivers.
#include <stdint.h>
#include "drivers.h"

static volatile uint32_t pin_hits;
static void on_pin(unsigned pin) { (void)pin; pin_hits++; }
static uint8_t src[256], dst[256];

int main(void) {
    irq_init();
    uart_config(115200, 0, 0);
    uart_write("hello\n", 6);
    spi_config(1000000, SPI_MODE0, 0);
    uint8_t id[4], cmd[4] = {0x9F, 0x9F, 0x9F, 0x9F};
    spi_select(); spi_xfer(cmd, id, 4); spi_deselect();
    i2c_config(400000, 0);
    uint8_t reg = 0x10, r[2];
    i2c_write_read(0x50, &reg, 1, r, 2);
    pwm_config(20000, 0, 0); pwm_set_duty_permille(0, 500); pwm_channel(0, 1, 0); pwm_start();
    dma_memcpy(dst, src, 256);
    timer_init(1000000);
    delay_us(10);
    gpio_irq_attach(4, on_pin, 3);
    irq_global_enable();
    while (!pin_hits) { }
    return id[0] + r[0] + r[1] + dst[3];
}
