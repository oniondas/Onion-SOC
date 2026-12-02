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
#define IRQ_SRC_I2C   5
#define IRQ_SRC_PWM   6
#define IRQ_SRC_WDT   7
#define IRQ_SRC_DMA   8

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
#define ACC_CTRL_PACK  (1u << 4)   /* v2.1: buffer word i = {e[2i+1], e[2i]} */
#define SPM_BASE       0x20010000u /* v2.1: 8 KB uncached scratchpad */
#define SPM_SIZE       8192u
#define ACC_ST_BUSY    (1u << 0)
#define ACC_ST_DONE    (1u << 1)

// ---- v2 blocks (docs/v2/i2c.md, pwm.md, wdt.md, dma.md)
#define I2C_BASE      0x20006000u
#define I2C_PRESCALE  REG32(I2C_BASE + 0x00)
#define I2C_CTRL      REG32(I2C_BASE + 0x04)
#define I2C_TXDATA    REG32(I2C_BASE + 0x08)
#define I2C_CMD       REG32(I2C_BASE + 0x0C)
#define I2C_STATUS    REG32(I2C_BASE + 0x10)
#define I2C_RXDATA    REG32(I2C_BASE + 0x14)
#define I2C_CMD_STA   (1u << 0)
#define I2C_CMD_WR    (1u << 1)
#define I2C_CMD_RD    (1u << 2)
#define I2C_CMD_STO   (1u << 3)
#define I2C_CMD_NACK  (1u << 4)
#define I2C_ST_BUSY   (1u << 0)
#define I2C_ST_RXACK  (1u << 1)
#define I2C_ST_AL     (1u << 2)
#define I2C_ST_DONE   (1u << 3)

#define PWM_BASE      0x20007000u
#define PWM_CTRL      REG32(PWM_BASE + 0x00)
#define PWM_PRESC     REG32(PWM_BASE + 0x04)
#define PWM_TOP       REG32(PWM_BASE + 0x08)
#define PWM_COUNT     REG32(PWM_BASE + 0x0C)
#define PWM_STATUS    REG32(PWM_BASE + 0x10)
#define PWM_DEADTIME  REG32(PWM_BASE + 0x14)
#define PWM_CHCTRL    REG32(PWM_BASE + 0x18)
#define PWM_CMP(i)    REG32(PWM_BASE + 0x20 + 4 * (i))

#define WDT_BASE      0x20008000u
#define WDT_CTRL      REG32(WDT_BASE + 0x00)
#define WDT_LOAD      REG32(WDT_BASE + 0x04)
#define WDT_WINDOW    REG32(WDT_BASE + 0x08)
#define WDT_WARN      REG32(WDT_BASE + 0x0C)
#define WDT_KICK      REG32(WDT_BASE + 0x10)
#define WDT_COUNT     REG32(WDT_BASE + 0x14)
#define WDT_STATUS    REG32(WDT_BASE + 0x18)
#define WDT_KEY       0xC0FFEE00u

#define DMA_BASE      0x20009000u
#define DMA_CTRL(c)   REG32(DMA_BASE + 0x20 * (c) + 0x00)
#define DMA_SRC(c)    REG32(DMA_BASE + 0x20 * (c) + 0x04)
#define DMA_DST(c)    REG32(DMA_BASE + 0x20 * (c) + 0x08)
#define DMA_COUNT(c)  REG32(DMA_BASE + 0x20 * (c) + 0x0C)
#define DMA_STATUS(c) REG32(DMA_BASE + 0x20 * (c) + 0x10)
#define DMA_START     (1u << 0)
#define DMA_IRQ       (1u << 1)
#define DMA_SSIZE(s)  ((uint32_t)(s) << 2)
#define DMA_DSIZE(s)  ((uint32_t)(s) << 4)
#define DMA_SINC      (1u << 6)
#define DMA_DINC      (1u << 7)
#define DMA_SEXT      (1u << 8)
#define DMA_ST_BUSY   (1u << 0)
#define DMA_ST_DONE   (1u << 1)
#define DMA_ST_ERR    (1u << 2)

/* v2.2: CLIC (core-local interrupt controller, Smclic + Smclicshv draft). Active when
   mtvec[1:0] = 3; see docs/v2.2/clic.md. */
#define CLIC_BASE      0x20020000u
#define CLIC_CFG       REG32(CLIC_BASE + 0x0000)   /* [3:0] mnlbits */
#define CLIC_INFO      REG32(CLIC_BASE + 0x0004)
#define CLIC_INT(i)    REG32(CLIC_BASE + 0x1000 + 4 * (i))
#define CLIC_IP(i)     (*(volatile uint8_t *)(CLIC_BASE + 0x1000 + 4 * (i) + 0))
#define CLIC_IE(i)     (*(volatile uint8_t *)(CLIC_BASE + 0x1000 + 4 * (i) + 1))
#define CLIC_ATTR(i)   (*(volatile uint8_t *)(CLIC_BASE + 0x1000 + 4 * (i) + 2))
#define CLIC_CTL(i)    (*(volatile uint8_t *)(CLIC_BASE + 0x1000 + 4 * (i) + 3))
#define CLIC_ATTR_SHV  (1u << 0)   /* hardware vectored */
#define CLIC_ATTR_EDGE (1u << 1)   /* edge (1) / level (0) triggered */
#define CLIC_ATTR_NEG  (1u << 2)   /* falling / active low */
#define CLIC_ID_MSI    3
#define CLIC_ID_MTI    7
#define CLIC_ID_MEI    11
#define CLIC_ID_UART   16
#define CLIC_ID_GPIO   17
#define CLIC_ID_SPI    18
#define CLIC_ID_ACC    19
#define CLIC_ID_I2C    20
#define CLIC_ID_PWM    21
#define CLIC_ID_WDT    22
#define CLIC_ID_DMA    23

/* v2.2: power management unit (docs/v2.2/pmu.md) */
#define PMU_BASE       0x2000A000u
#define PMU_CTRL       REG32(PMU_BASE + 0x00)
#define PMU_CLKEN      REG32(PMU_BASE + 0x04)
#define PMU_STATUS     REG32(PMU_BASE + 0x08)
#define PMU_SLEEPCYC   REG32(PMU_BASE + 0x0C)
#define PMU_STOPCYC    REG32(PMU_BASE + 0x10)
#define PMU_WAKES      REG32(PMU_BASE + 0x14)
#define PMU_CTRL_DEEP        (1u << 0)
#define PMU_CTRL_SLEEPONEXIT (1u << 1)
#define PMU_CLK_UART   (1u << 0)
#define PMU_CLK_GPIO   (1u << 1)
#define PMU_CLK_SPI    (1u << 2)
#define PMU_CLK_ACC    (1u << 3)
#define PMU_CLK_I2C    (1u << 4)
#define PMU_CLK_PWM    (1u << 5)
#define PMU_CLK_DMA    (1u << 6)
#define PMU_CLK_ALL    0x7Fu
#define PMU_ST_LASTSTOP (1u << 0)
#define PMU_ST_HELDOFF  (1u << 1)

#define SIM_EXIT      REG32(0x2000F000u)
#define SIM_PUTC      REG32(0x2000F004u)

static inline uint32_t read_mcycle(void)   { uint32_t v; __asm__ volatile("csrr %0, mcycle" : "=r"(v)); return v; }
static inline uint32_t read_minstret(void) { uint32_t v; __asm__ volatile("csrr %0, minstret" : "=r"(v)); return v; }
static inline void sim_exit(uint32_t code) { SIM_EXIT = (code << 1) | 1u; for (;;) {} }

#endif
