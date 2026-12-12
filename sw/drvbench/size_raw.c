// size_raw.c — code-size reference: one small application written with raw
// register access only (compare with size_drv.c, which does the same through
// the drivers). Not run; only compiled and measured by size.sh.
#include <stdint.h>
#include "soc.h"

static volatile uint32_t pin_hits;
void trap_handler(uint32_t mcause, uint32_t mepc) {      // CLINT mode, via crt0
    (void)mepc;
    if (mcause == 0x8000000Bu && INTC_CLAIM == IRQ_SRC_GPIO) { GPIO_IP = GPIO_IP; pin_hits++; }
}
static void putc_raw(char c) { while (UART_STATUS & UART_ST_TXFULL) { } UART_TXDATA = (uint8_t)c; }
static uint8_t spi_raw(uint8_t b) { SPI_DATA = b; while (!(SPI_STATUS & 2u)) { } return (uint8_t)SPI_DATA; }
static int i2c_cmd(uint32_t c, uint8_t d) {
    if (c & I2C_CMD_WR) I2C_TXDATA = d;
    I2C_CMD = c;
    uint32_t st;
    while (!((st = I2C_STATUS) & (I2C_ST_DONE | I2C_ST_AL))) { }
    return (st & I2C_ST_AL) || ((c & I2C_CMD_WR) && (st & I2C_ST_RXACK));
}
static uint8_t src[256], dst[256];

int main(void) {
    UART_BAUDDIV = 867; UART_CTRL = 3;
    for (const char *s = "hello\n"; *s; s++) putc_raw(*s);
    SPI_CLKDIV = 49; SPI_CTRL = 0; SPI_CS = 0;
    uint8_t id[4];
    for (int i = 0; i < 4; i++) id[i] = spi_raw(0x9F);
    SPI_CS = 1;
    I2C_PRESCALE = 61; I2C_CTRL = 1;
    uint8_t r[2];
    if (i2c_cmd(I2C_CMD_STA | I2C_CMD_WR, 0x50 << 1) || i2c_cmd(I2C_CMD_WR, 0x10)) i2c_cmd(I2C_CMD_STO, 0);
    else {
        i2c_cmd(I2C_CMD_STA | I2C_CMD_WR, 0x50 << 1 | 1);
        i2c_cmd(I2C_CMD_RD, 0); r[0] = (uint8_t)I2C_RXDATA;
        i2c_cmd(I2C_CMD_RD | I2C_CMD_NACK | I2C_CMD_STO, 0); r[1] = (uint8_t)I2C_RXDATA;
    }
    PWM_PRESC = 0; PWM_TOP = 4999; PWM_CMP(0) = 2500; PWM_CHCTRL = 1; PWM_CTRL = 1;
    __asm__ volatile("fence.i" ::: "memory");
    DMA_SRC(0) = (uint32_t)src; DMA_DST(0) = (uint32_t)dst; DMA_COUNT(0) = 64;
    DMA_CTRL(0) = DMA_START | DMA_SSIZE(2) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC;
    while (DMA_STATUS(0) & DMA_ST_BUSY) { }
    DMA_STATUS(0) = DMA_ST_DONE;
    __asm__ volatile("fence.i" ::: "memory");
    TIMER_PRE = 99;
    uint32_t t = TIMER_LO + 10; while ((int32_t)(TIMER_LO - t) < 0) { }
    GPIO_IE = 1u << 4; INTC_ENABLE = 1u << IRQ_SRC_GPIO;
    __asm__ volatile("csrs mie, %0\n\tcsrsi mstatus, 8" :: "r"(1u << 11));
    while (!pin_hits) { }
    return id[0] + r[0] + r[1] + dst[3];
}
