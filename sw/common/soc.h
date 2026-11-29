// soc.h — OnionSoC register map for C firmware (mirrors docs/spec/memory_map.md)
#ifndef ONION_SOC_H
#define ONION_SOC_H
#include <stdint.h>

#define REG32(a) (*(volatile uint32_t *)(a))

#define SRAM_BASE     0x10000000u
#define SRAM_SIZE     0x00010000u

#define UART_BASE     0x20000000u
#define UART_TXDATA   REG32(UART_BASE + 0x00)
#define UART_RXDATA   REG32(UART_BASE + 0x04)
#define UART_STATUS   REG32(UART_BASE + 0x08)
#define UART_CTRL     REG32(UART_BASE + 0x0C)
#define UART_BAUDDIV  REG32(UART_BASE + 0x10)
#define UART_ST_TXFULL  (1u << 0)
#define UART_ST_TXEMPTY (1u << 1)
#define UART_ST_RXVALID (1u << 2)
#define UART_ST_TXBUSY  (1u << 5)

#define GPIO_BASE     0x20001000u
#define GPIO_OUT      REG32(GPIO_BASE + 0x00)
#define GPIO_OE       REG32(GPIO_BASE + 0x04)
#define GPIO_IN       REG32(GPIO_BASE + 0x08)
#define GPIO_IE       REG32(GPIO_BASE + 0x0C)
#define GPIO_IP       REG32(GPIO_BASE + 0x10)
#define GPIO_SET      REG32(GPIO_BASE + 0x14)
#define GPIO_CLR      REG32(GPIO_BASE + 0x18)

#define TIMER_BASE    0x20002000u
#define TIMER_MSIP    REG32(TIMER_BASE + 0x00)
#define TIMER_CMP_LO  REG32(TIMER_BASE + 0x08)
#define TIMER_CMP_HI  REG32(TIMER_BASE + 0x0C)
#define TIMER_LO      REG32(TIMER_BASE + 0x10)
#define TIMER_HI      REG32(TIMER_BASE + 0x14)
#define TIMER_PRE     REG32(TIMER_BASE + 0x18)

#define SPI_BASE      0x20003000u
#define SPI_DATA      REG32(SPI_BASE + 0x00)
#define SPI_STATUS    REG32(SPI_BASE + 0x04)
#define SPI_CTRL      REG32(SPI_BASE + 0x08)
#define SPI_CLKDIV    REG32(SPI_BASE + 0x0C)
#define SPI_CS        REG32(SPI_BASE + 0x10)

#define INTC_BASE     0x20004000u
#define INTC_PENDING  REG32(INTC_BASE + 0x00)
#define INTC_ENABLE   REG32(INTC_BASE + 0x04)
#define INTC_CLAIM    REG32(INTC_BASE + 0x08)
#define IRQ_SRC_UART  1
#define IRQ_SRC_GPIO  2
#define IRQ_SRC_SPI   3
#define IRQ_SRC_ACC   4

#define ACC_BASE      0x20005000u
#define ACC_CTRL      REG32(ACC_BASE + 0x000)
#define ACC_STATUS    REG32(ACC_BASE + 0x004)
#define ACC_LEN       REG32(ACC_BASE + 0x008)
#define ACC_TAPS      REG32(ACC_BASE + 0x00C)
#define ACC_SHIFT     REG32(ACC_BASE + 0x010)
#define ACC_RESULT    REG32(ACC_BASE + 0x014)
#define ACC_CYCLES    REG32(ACC_BASE + 0x018)
#define ACC_WBUF(i)   REG32(ACC_BASE + 0x400 + 4 * (i))
#define ACC_XBUF(i)   REG32(ACC_BASE + 0x800 + 4 * (i))
#define ACC_YBUF(i)   REG32(ACC_BASE + 0xC00 + 4 * (i))
#define ACC_CTRL_START (1u << 0)
#define ACC_CTRL_FIR   (1u << 1)
#define ACC_CTRL_IRQ   (1u << 2)
#define ACC_CTRL_RELU  (1u << 3)
#define ACC_ST_BUSY    (1u << 0)
#define ACC_ST_DONE    (1u << 1)

#define SIM_EXIT      REG32(0x2000F000u)
#define SIM_PUTC      REG32(0x2000F004u)

static inline uint32_t read_mcycle(void)   { uint32_t v; __asm__ volatile("csrr %0, mcycle" : "=r"(v)); return v; }
static inline uint32_t read_minstret(void) { uint32_t v; __asm__ volatile("csrr %0, minstret" : "=r"(v)); return v; }
static inline void sim_exit(uint32_t code) { SIM_EXIT = (code << 1) | 1u; for (;;) {} }

#endif
