// Native check of the block-diagram activity counters: runs a program and prints
// per-interval counts, so they can be compared with what the firmware does.
#include <cstdio>
#include <cstdint>
#include <string>
extern "C" {
int sim_load(const char *, double); uint32_t sim_run(uint32_t); const char *sim_uart_take(); uint32_t sim_uart_take_len();
uint32_t *sim_act_ptr(); void sim_act_clear(); uint32_t *sim_txn_ptr(); uint32_t sim_txn_len(); void sim_ev_clear();
int sim_probe_n(); const char *sim_probe_path(int); int sim_probe_width(int); uint32_t *sim_probe_read(int, int);
uint32_t sim_version(); double sim_cycle(); double sim_instret();
}
int main(int argc, char **argv) {
    sim_load(argv[1], 40e6);
    long n = argc > 2 ? atol(argv[2]) : 2000000;
    sim_run(n);
    uint32_t *a = sim_act_ptr();
    printf("v%u cycles %u retired %u (instret %.0f) IF %u ID %u EX %u MEM %u WB %u\n", sim_version(), a[0], a[1], sim_instret(), a[2], a[3], a[4], a[5], a[6]);
    printf("dstall %u lduse %u mdu %u misp %u trap %u sleep %u\n", a[7], a[8], a[9], a[10], a[11], a[12]);
    printf("I$ fetch %u miss %u busy %u | D$ acc %u fill %u wb %u unc %u busy %u | acc %u dma %u\n", a[13], a[14], a[15], a[16], a[17], a[18], a[19], a[20], a[21], a[22]);
    printf("master AR/R/AW/W:"); for (int m = 0; m < 4; m++) printf("  m%d %u/%u/%u/%u", m, a[24 + m], a[28 + m], a[32 + m], a[36 + m]); printf("\n");
    printf("slave R/W:"); for (int s = 0; s < 14; s++) if (a[40 + s] | a[56 + s]) printf("  s%d %u/%u", s, a[40 + s], a[56 + s]); printf("\n");
    printf("irq edges:"); for (int k = 0; k < 12; k++) printf(" %u", a[72 + k]); printf("\n");
    uint32_t tl = sim_txn_len(), *t = sim_txn_ptr();
    printf("txn %u, first:", tl / 4); for (uint32_t k = 0; k < tl && k < 40; k += 4) printf(" [c%u m%u %s len%u %08x]", t[k], t[k + 2] & 7, t[k + 2] & 8 ? "W" : "R", t[k + 2] >> 8, t[k + 3]); printf("\n");
    for (int i = 0; i < sim_probe_n(); i++) { uint32_t *v = sim_probe_read(i, 0); if (i < 8 || i % 9 == 0) printf("  %-28s w%-3d %08x\n", sim_probe_path(i), sim_probe_width(i), v[0]); }
    std::string u = sim_uart_take(); printf("--- uart:\n%s\n", u.c_str());
    return 0;
}
