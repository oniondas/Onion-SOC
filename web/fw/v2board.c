// v2board.c — the v2 peripherals on the board
//
//   RGB LED     PWM channels 0/1/2 (R/G/B), 40 kHz, 0..999 duty: a colour wheel
//               SW[2:0] speed, SW7 freeze
//   EEPROM      24C02 on I2C (0x50): a 16-bit boot counter at address 0, read and
//               incremented on every boot, so it counts watchdog resets
//   watchdog    50 ms timeout (chip time), kicked every 5 ms by the main loop
//               BTN0  "hang": stop kicking -> TIMEOUT reset after 50 ms
//               BTN1  "wild write": a bad key to KICK -> immediate BADKEY reset
//               SW6   lock the watchdog (CTRL can no longer be changed)
//   HEX1:0      boot count (low byte), LEDs: watchdog counter as a bar graph
//   UART        reset cause and boot count at each boot
#include "board.h"

static uint32_t i2c(uint32_t cmd, uint32_t data) {
    if (cmd & I2C_CMD_WR) I2C_TXDATA = data;
    I2C_CMD = cmd;
    while (I2C_STATUS & I2C_ST_BUSY) { }
    uint32_t st = I2C_STATUS;
    I2C_STATUS = I2C_ST_DONE;
    return st;
}
static int ee_read(uint8_t a, uint8_t *buf, int n) {
    int ok = !(i2c(I2C_CMD_STA | I2C_CMD_WR, 0x50 << 1) & I2C_ST_RXACK);
    ok &= !(i2c(I2C_CMD_WR, a) & I2C_ST_RXACK);
    ok &= !(i2c(I2C_CMD_STA | I2C_CMD_WR, 0x50 << 1 | 1) & I2C_ST_RXACK);
    for (int i = 0; i < n; i++) {
        i2c(I2C_CMD_RD | (i == n - 1 ? I2C_CMD_NACK | I2C_CMD_STO : 0), 0);
        buf[i] = I2C_RXDATA;
    }
    return ok;
}
static int ee_write(uint8_t a, const uint8_t *buf, int n) {
    int ok = !(i2c(I2C_CMD_STA | I2C_CMD_WR, 0x50 << 1) & I2C_ST_RXACK);
    ok &= !(i2c(I2C_CMD_WR, a) & I2C_ST_RXACK);
    for (int i = 0; i < n; i++)
        ok &= !(i2c(I2C_CMD_WR | (i == n - 1 ? I2C_CMD_STO : 0), buf[i]) & I2C_ST_RXACK);
    return ok;
}

// colour wheel: hue 0..1535 -> r,g,b 0..255
static void wheel(uint32_t h, uint32_t *r, uint32_t *g, uint32_t *b) {
    uint32_t x = h & 255;
    switch (h >> 8) {
    case 0: *r = 255; *g = x; *b = 0; break;
    case 1: *r = 255 - x; *g = 255; *b = 0; break;
    case 2: *r = 0; *g = 255; *b = x; break;
    case 3: *r = 0; *g = 255 - x; *b = 255; break;
    case 4: *r = x; *g = 0; *b = 255; break;
    default: *r = 255; *g = 0; *b = 255 - x; break;
    }
}

int main(void) {
    uart_init(BAUDDIV);
    GPIO_OE = LED_MASK | HEX_MASK;
    static const char *cause_s[4] = {"power-on", "WATCHDOG TIMEOUT", "watchdog early kick", "WATCHDOG BAD KEY"};
    uint32_t cause = (WDT_STATUS >> 1) & 3;
    WDT_STATUS = 0x10;                                   // clear the cause

    // boot counter in the I2C EEPROM (erased = 0xFFFF)
    I2C_PRESCALE = F_CPU / 400000u / 4;                  // ~400 kHz SCL
    I2C_CTRL = 1;
    uint8_t b[2] = {0, 0};
    int ok = ee_read(0, b, 2);
    uint32_t boots = (uint32_t)b[0] | (uint32_t)b[1] << 8;
    if (boots == 0xFFFF) boots = 0;
    boots++;
    b[0] = boots; b[1] = boots >> 8;
    ok &= ee_write(0, b, 2);
    hex2(boots);
    printf("\n== OnionSoC v2: PWM RGB LED, I2C EEPROM, watchdog ==\n");
    printf("reset cause: %s   boot #%u (counter kept in the I2C EEPROM%s)\n",
           cause_s[cause], boots, ok ? "" : ", EEPROM NOT RESPONDING");
    printf("BTN0 = hang (watchdog timeout), BTN1 = wild write to KICK (bad key), SW6 = lock\n");

    // watchdog: 50 ms
    const uint32_t load = 50000u * CYC_PER_US;
    WDT_LOAD = load;
    WDT_KICK = WDT_KEY;
    WDT_CTRL = 1;

    // PWM: 40 kHz, three channels
    const uint32_t top = F_CPU / 40000u - 1;
    PWM_PRESC = 0;
    PWM_TOP = top;
    PWM_CHCTRL = 0x111;                                  // ch0..2 EN
    PWM_CTRL = 1;

    uint32_t hue = 0, t_kick = mtime_lo(), t_hue = t_kick, locked = 0;
    for (;;) {
        uint32_t in = gpio_in(), now = mtime_lo();
        if (now - t_kick >= 5000u * CYC_PER_US) {
            t_kick = now;
            WDT_KICK = WDT_KEY;
        }
        if (now - t_hue >= 2000u * CYC_PER_US) {           // 2 ms per hue step
            t_hue = now;
            if (!(SW(in) & 0x80)) hue = (hue + 1 + 4 * (SW(in) & 7)) % 1536;
            uint32_t r, g, bl;
            wheel(hue, &r, &g, &bl);
            PWM_CMP(0) = r * (top + 1) / 256;
            PWM_CMP(1) = g * (top + 1) / 256;
            PWM_CMP(2) = bl * (top + 1) / 256;
            uint32_t lvl = WDT_COUNT * 9 / (load + 1);     // 0..8 LEDs
            leds((1u << lvl) - 1);
        }
        if ((SW(in) & 0x40) && !locked) {
            WDT_CTRL = 1u | (1u << 2);
            locked = 1;
            printf("watchdog LOCKED (CTRL=%x): it cannot be disabled until it bites\n", WDT_CTRL);
        }
        if (in & BTN0) {
            printf("BTN0: hanging (no more kicks)...\n");
            for (;;) {
                uint32_t lvl = WDT_COUNT * 9 / (load + 1);
                leds((1u << lvl) - 1);
            }
        }
        if (in & BTN1) {
            printf("BTN1: wild write to the KICK register\n");
            while ((UART_STATUS & (UART_ST_TXEMPTY | UART_ST_TXBUSY)) != UART_ST_TXEMPTY) { }
            WDT_KICK = 0xDEADBEEFu;
        }
    }
}
