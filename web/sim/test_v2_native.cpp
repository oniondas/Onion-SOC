// Native check of the v2 board parts (fw/v2board.c): RGB PWM duty, EEPROM boot
// counter across watchdog resets (timeout via BTN0, bad key via BTN1).
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <string>
extern "C" {
int sim_load(const char *, double); uint32_t sim_run(uint32_t); const char *sim_uart_take(); uint32_t sim_uart_take_len();
void sim_set_inputs(uint32_t, uint32_t); uint32_t *sim_pwm_duty(); uint8_t *sim_eeprom_ptr(); uint32_t sim_chip_resets();
uint32_t sim_wdt_count(); uint32_t sim_wdt_load(); void sim_ev_clear();
}
static std::string uart;
static void run(long n) {
    for (long d = 0; d < n; d += 100000) {
        sim_run(100000);
        const char *s = sim_uart_take(); uart.append(s, sim_uart_take_len());
        sim_ev_clear();
    }
}
int main(int argc, char **argv) {
    sim_load(argv[1], 40e6);
    int fails = 0;
    run(3000000);
    uint32_t *d = sim_pwm_duty();
    run(400000);
    d = sim_pwm_duty();
    printf("duty R/G/B = %.1f%% %.1f%% %.1f%%, wdt %u/%u\n", d[0] / 100.0, d[1] / 100.0, d[2] / 100.0, sim_wdt_count(), sim_wdt_load());
    fails += d[0] + d[1] + d[2] == 0;
    sim_set_inputs(0, 1); run(200000); sim_set_inputs(0, 0);       // BTN0: hang
    run(3000000);
    sim_set_inputs(0, 2); run(200000); sim_set_inputs(0, 0);       // BTN1: bad key
    run(2000000);
    uint8_t *e = sim_eeprom_ptr();
    printf("%s", uart.c_str());
    printf("\n[v2 native] chip resets %u, EEPROM boot counter %u\n", sim_chip_resets(), e[0] | e[1] << 8);
    fails += sim_chip_resets() != 2;
    fails += (e[0] | e[1] << 8) != 3;
    fails += uart.find("WATCHDOG TIMEOUT   boot #2") == std::string::npos;
    fails += uart.find("WATCHDOG BAD KEY   boot #3") == std::string::npos;
    printf("[v2 native] %s\n", fails ? "FAIL" : "PASS");
    return fails;
}
