// chaser.c — LED chaser driven by the machine-timer interrupt (CLINT mtimecmp)
//
//   SW2..SW0  step period = (SW[2:0] + 1) x 1 ms of chip time
//   SW6       pattern: 0 = single running light, 1 = "bounce" (back and forth)
//   SW7       direction (running-light mode)
//   HEX1:0    lap counter
//   UART      one line per lap with the chip time measured by mtime
// The step happens inside the interrupt handler; main() only reports.
#include "board.h"

static volatile uint32_t pos, dir = 1, laps, lap_flag, step_period;
static uint32_t next_deadline;

void trap_handler(uint32_t mcause, uint32_t mepc) {
    if ((int32_t)mcause < 0 && (mcause & 0x1F) == 7) {      // machine timer interrupt
        uint32_t sw = SW(gpio_in());
        step_period = ((sw & 7) + 1) * 1000u * CYC_PER_US;
        if (sw & 0x40) {                                     // bounce
            if (pos == 7) dir = (uint32_t)-1;
            if (pos == 0) { dir = 1; laps++; lap_flag = 1; }
            pos += dir;
        } else if (sw & 0x80) {                              // right to left
            pos = (pos - 1) & 7;
            if (pos == 7) { laps++; lap_flag = 1; }
        } else {
            pos = (pos + 1) & 7;
            if (pos == 0) { laps++; lap_flag = 1; }
        }
        leds(1u << pos);
        hex2(laps);
        next_deadline += step_period;                        // drift-free: absolute deadlines
        timer_arm_at(next_deadline);
        return;
    }
    printf("\nunexpected trap mcause=%x mepc=%x\n", mcause, mepc);
    for (;;) { }
}

int main(void) {
    uart_init(BAUDDIV);
    GPIO_OE = LED_MASK | HEX_MASK;
    printf("\n== OnionSoC LED chaser (timer interrupt) ==\n");
    printf("board clock %u MHz, UART BAUDDIV=%u\n", F_CPU / 1000000u, BAUDDIV);
    printf("SW[2:0] = step period in ms - 1, SW6 = bounce, SW7 = direction\n\n");
    leds(1);
    hex2(0);
    step_period = 1000u * CYC_PER_US;
    next_deadline = mtime_lo() + step_period;
    timer_arm_at(next_deadline);
    csr_set_mie(MIE_MTIE);
    irq_on();
    uint32_t last = mtime_lo();
    for (;;) {
        if (lap_flag) {
            lap_flag = 0;
            uint32_t now = mtime_lo();
            printf("lap %u  t=", laps);
            print_time(now);
            printf("  (lap ");
            print_time(now - last);
            printf(")  mcycle %u\n", read_mcycle());
            last = now;
        }
    }
}
