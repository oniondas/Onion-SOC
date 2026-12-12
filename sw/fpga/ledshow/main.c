// ledshow — slow LED chaser for the Arty board's camera (sw/fpga/ledshow)
//
// gpio_o[7:0] drive eight LEDs (fpga/arty/arty_top.sv): gpio_o[3:0] -> LD4..LD7,
// gpio_o[7:4] -> LD0..LD3 green; gpio_o[8]/[9] -> LD0 red/blue. It first shows
// a colour sequence on LD0 (2 s each), then runs the chaser.
// One step every STEP_MS milliseconds (150 ms default; the board build uses
// STEP_MS=700 for the 6 fps camera). Every sweep prints the sweep number and the
// measured cycles per step over the UART, which ties the LED pattern to the
// console log by time.
//
// v2.2: written on the driver layer. Delays come from the machine timer at a
// 1 kHz tick (timer_init + delay_ms) instead of counting mcycle, so they stay
// right while the core sleeps or takes interrupts, and the clock frequency
// is one build knob (SOC_CLK_HZ, from CLK_HZ in the Makefile).
#include "lib.h"
#include "drivers.h"

#ifndef STEP_MS
#define STEP_MS 150u
#endif
#ifndef UART_DIV
#define UART_DIV 867
#endif

int main(void) {
    uart_config(SOC_CLK_HZ / (UART_DIV + 1u), 0, 0);
    timer_init(1000);                               // 1 tick = 1 ms
    gpio_output(0x3FFu);
    printf("\n=== OnionSoC on Arty A7-35T: LED chaser (driver build) ===\n");
    printf("clk %u Hz, %u ms per step, LEDs = gpio_o[7:0], timer tick %u Hz\n",
           SOC_CLK_HZ, STEP_MS, timer_tick_hz());
    // LD0 colour test: the board camera sees LD0 best. Each colour is printed
    // just before it is set, so the console and the video can be lined up.
    static const struct { uint32_t bits; const char *name; } col[] = {
        {1u << 8, "red"}, {1u << 4, "green"}, {1u << 9, "blue"},
        {(1u << 8) | (1u << 4), "yellow"}, {(1u << 8) | (1u << 9), "magenta"},
        {(1u << 4) | (1u << 9), "cyan"}, {(1u << 8) | (1u << 4) | (1u << 9), "white"}, {0, "off"}};
    for (int r = 0; r < 2; r++)
        for (unsigned c = 0; c < sizeof col / sizeof col[0]; c++) {
            printf("LD0 %s\n", col[c].name);
            gpio_write(0x3FFu, col[c].bits);
            delay_ticks(2000);                      // 2 s per colour (camera runs at 6 fps)
        }
    for (uint32_t sweep = 1;; sweep++) {
        uint32_t t0 = cycles();
        for (int i = 0; i < 14; i++) {              // 0..7..1, then the next sweep starts at 0
            int pos = i < 8 ? i : 14 - i;
            gpio_write(0xFFu, 1u << pos);
            delay_ticks(STEP_MS);
        }
        uint32_t dt = cycles() - t0;
        printf("sweep %u: %u cycles for 14 steps (%u per step)\n", sweep, dt, dt / 14u);
        if (sweep % 4 == 0) {                       // every 4th sweep: all on, then all off
            printf("all LEDs on\n");
            gpio_write(0xFFu, 0xFFu); delay_ticks(STEP_MS * 3u);
            printf("all LEDs off\n");
            gpio_write(0xFFu, 0x00u); delay_ticks(STEP_MS * 3u);
        }
    }
    return 0;
}
