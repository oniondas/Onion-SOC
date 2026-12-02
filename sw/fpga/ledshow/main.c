// ledshow — slow LED chaser for the Arty board's camera (sw/fpga/ledshow)
//
// gpio_o[7:0] drive eight LEDs (fpga/arty/arty_top.sv): gpio_o[3:0] -> LD4..LD7,
// gpio_o[7:4] -> LD0..LD3 green; gpio_o[8]/[9] -> LD0 red/blue. It first shows
// a colour sequence on LD0 (2 s each), then runs the chaser.
// One step every STEP_MS milliseconds, timed with mcycle (CLK_HZ cycles per second),
// (150 ms default; the board build uses STEP_MS=700 for the 6 fps camera). Every sweep prints the
// sweep number and the measured cycles per step over the UART, which ties the
// LED pattern to the console log by time.
#include "soc.h"
#include "lib.h"

#ifndef CLK_HZ
#define CLK_HZ 50000000u
#endif
#ifndef STEP_MS
#define STEP_MS 150u
#endif

static inline uint32_t mcycle(void) { uint32_t v; __asm__ volatile("csrr %0, mcycle" : "=r"(v)); return v; }

static void wait_cycles(uint32_t n) {
    uint32_t t0 = mcycle();
    while ((uint32_t)(mcycle() - t0) < n) { }
}

int main(void) {
    uart_init(UART_DIV);
    GPIO_OE = 0xFFu;
    printf("\n=== OnionSoC v2.1 on Arty A7-35T: LED chaser ===\n");
    printf("clk %u Hz, %u ms per step, LEDs = gpio_o[7:0]\n", CLK_HZ, STEP_MS);
    const uint32_t step = CLK_HZ / 1000u * STEP_MS;
    // LD0 colour test: the board camera sees LD0 best. Each colour is printed
    // just before it is set, so the console and the video can be lined up.
    static const struct { uint32_t bits; const char *name; } col[] = {
        {1u << 8, "red"}, {1u << 4, "green"}, {1u << 9, "blue"},
        {(1u << 8) | (1u << 4), "yellow"}, {(1u << 8) | (1u << 9), "magenta"},
        {(1u << 4) | (1u << 9), "cyan"}, {(1u << 8) | (1u << 4) | (1u << 9), "white"}, {0, "off"}};
    GPIO_OE = 0x3FFu;
    for (int r = 0; r < 2; r++)
        for (unsigned c = 0; c < sizeof col / sizeof col[0]; c++) {
            printf("LD0 %s\n", col[c].name);
            GPIO_OUT = col[c].bits;
            wait_cycles(CLK_HZ * 2u);                  // 2 s per colour (camera runs at 6 fps)
        }
    for (uint32_t sweep = 1;; sweep++) {
        uint32_t t0 = mcycle();
        for (int i = 0; i < 14; i++) {                 // 0..7..1, then the next sweep starts at 0
            int pos = i < 8 ? i : 14 - i;
            GPIO_OUT = 1u << pos;
            wait_cycles(step);
        }
        uint32_t dt = mcycle() - t0;
        printf("sweep %u: %u cycles for 14 steps (%u per step)\n", sweep, dt, dt / 14u);
        if (sweep % 4 == 0) {                          // every 4th sweep: all on, then all off
            printf("all LEDs on\n");
            GPIO_OUT = 0xFFu; wait_cycles(step * 3u);
            printf("all LEDs off\n");
            GPIO_OUT = 0x00u; wait_cycles(step * 3u);
        }
    }
    return 0;
}
