// Native smoke test of board.cpp: run a firmware, print UART + speed.
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>
extern "C" {
int sim_load(const char *, double); uint32_t sim_run(uint32_t); const char *sim_uart_take(); uint32_t sim_uart_take_len();
void sim_set_inputs(uint32_t, uint32_t); void sim_uart_send(uint32_t); uint32_t sim_gpio_o(); void sim_ev_clear(); uint32_t sim_ev_len(); uint32_t sim_dac_len(); uint32_t sim_dac(int);
}
int main(int argc, char **argv) {
    sim_load(argv[1], atof(argv[2]));
    long n = atol(argv[3]);
    const char *typed = argc > 4 ? argv[4] : "";
    uint32_t sw = argc > 5 ? strtoul(argv[5], 0, 0) : 0;
    sim_set_inputs(sw, 0);
    auto t0 = std::chrono::steady_clock::now();
    long done = 0; size_t ti = 0; long evs = 0, dacs = 0;
    while (done < n) {
        done += sim_run(100000);
        if (done > 2000000 && typed[ti]) { sim_uart_send(typed[ti] == '|' ? '\r' : typed[ti]); ti++; }
        if (done == 3000000) sim_set_inputs(sw, 1); if (done == 3500000) sim_set_inputs(sw, 0);
        if (done == 5000000) sim_set_inputs(sw, 1); if (done == 5500000) sim_set_inputs(sw, 0);
        const char *s = sim_uart_take(); fwrite(s, 1, sim_uart_take_len(), stdout);
        evs += sim_ev_len(); dacs += sim_dac_len(); sim_ev_clear();
    }
    double dt = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    printf("\n[native] %ld cycles in %.2f s = %.2f Mcyc/s; gpio_o=%08x events=%ld dac=%ld dacA=%u dacB=%u\n", done, dt, done / dt / 1e6, sim_gpio_o(), evs, dacs, sim_dac(0), sim_dac(1));
}
