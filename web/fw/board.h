// board.h — pin map and helpers for the OnionSoC virtual board (web demo)
//
//   gpio_o[7:0]   LED0..LED7                 gpio_i[0]     boot strap (tied 0: boot from SRAM)
//   gpio_o[15:8]  HEX0 7-seg {dp,g,f,e,d,c,b,a} gpio_i[15:8]  SW0..SW7 slide switches
//   gpio_o[23:16] HEX1 7-seg (tens digit)    gpio_i[17:16] BTN0, BTN1 push buttons
//   UART          USB-UART bridge, 115200 8N1
//   SPI           2-channel 12-bit DAC, 16-bit frame: [15] ch B, [13] gain 1x, [12] /SHDN, [11:0] code
//
// F_CPU is the board oscillator, given at build time (each demo is built for 40 MHz and 80 MHz).
#ifndef ONION_BOARD_H
#define ONION_BOARD_H
#include <stdint.h>
#include "soc.h"
#include "lib.h"

#ifndef F_CPU
#define F_CPU 40000000u
#endif
#define BAUD        115200u
#define BAUDDIV     ((F_CPU + BAUD / 2) / BAUD - 1)      // one bit = BAUDDIV+1 clocks
#define CYC_PER_US  (F_CPU / 1000000u)

#define LED_MASK    0x000000FFu
#define HEX_MASK    0x00FFFF00u
#define SW(v)       (((v) >> 8) & 0xFFu)
#define BTN0        (1u << 16)
#define BTN1        (1u << 17)

static const uint8_t SEG7[16] = {
    0x3F, 0x06, 0x5B, 0x4F, 0x66, 0x6D, 0x7D, 0x07, 0x7F, 0x6F, 0x77, 0x7C, 0x39, 0x5E, 0x79, 0x71};

static inline void leds(uint32_t v) {           // atomic update of LED bits only
    GPIO_CLR = LED_MASK & ~v;
    GPIO_SET = v & LED_MASK;
}
static inline void hex2(uint32_t v) {           // two hex digits on HEX1:HEX0
    uint32_t pat = ((uint32_t)SEG7[(v >> 4) & 0xF] << 16) | ((uint32_t)SEG7[v & 0xF] << 8);
    GPIO_CLR = HEX_MASK & ~pat;
    GPIO_SET = pat;
}
static inline uint32_t gpio_in(void) { return GPIO_IN; }

static inline uint32_t mtime_lo(void) { return TIMER_LO; }   // prescaler 0: one tick per clock
static inline void delay_cycles(uint32_t c) { uint32_t t = TIMER_LO; while (TIMER_LO - t < c) { } }
static inline void delay_us(uint32_t us) { delay_cycles(us * CYC_PER_US); }

static inline void csr_set_mie(uint32_t bits) { __asm__ volatile("csrs mie, %0" :: "r"(bits)); }
static inline void irq_on(void)  { __asm__ volatile("csrsi mstatus, 8"); }
static inline void irq_off(void) { __asm__ volatile("csrci mstatus, 8"); }
#define MIE_MSIE (1u << 3)
#define MIE_MTIE (1u << 7)
#define MIE_MEIE (1u << 11)

static inline void timer_arm_at(uint32_t when) {    // 64-bit compare written glitch-free
    TIMER_CMP_HI = 0xFFFFFFFFu;
    TIMER_CMP_LO = when;
    TIMER_CMP_HI = TIMER_HI;                         // fine for demos (no 2^32 wrap handling)
}
static inline void timer_stop(void) { TIMER_CMP_HI = 0xFFFFFFFFu; }

// SPI DAC (mode 0, CS manual). SCK = F_CPU / (2*(div+1)).
static inline void dac_init(void) { SPI_CTRL = 0; SPI_CLKDIV = 2; SPI_CS = 1; }
static inline void spi_byte(uint8_t b) {
    SPI_DATA = b;
    while (SPI_STATUS & 1u) { }
}
static inline void dac_write(int ch, uint32_t code) {
    uint32_t f = ((uint32_t)(ch & 1) << 15) | (1u << 13) | (1u << 12) | (code & 0xFFF);
    SPI_CS = 0;
    spi_byte((uint8_t)(f >> 8));
    spi_byte((uint8_t)f);
    SPI_CS = 1;
}

// print a cycle count as chip time, e.g. "12.345 ms"
static inline void print_time(uint32_t cycles) {
    uint32_t us = cycles / CYC_PER_US;
    if (us >= 1000) printf("%u.%03u ms", us / 1000, us % 1000);
    else printf("%u.%02u us", us, (cycles % CYC_PER_US) * 100 / CYC_PER_US);
}
#endif
