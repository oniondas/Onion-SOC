// sim_main.cpp — Verilator system testbench for OnionSoC
//
// Runs soc_top until the sim-control EXIT register is written or +max_cycles
// is reached. Also models the board around the chip:
//   * UART RX line idle-high; UART TX decoded at +uart_div (clocks/bit − 1)
//     and printed to stdout
//   * SPI MOSI looped back to MISO (loop-back test of the SPI master)
//   * GPIO inputs = GPIO outputs rotated by 8 (loop-back for the demo),
//     except bit 0 which comes from +gpio0 (boot-mode strap, default 0)
//   * +leds: print gpio_o[7:0] as a row of LEDs whenever it changes
//   * +wave (build with TRACE=1): dump every signal to +wave_file (default wave.vcd/.fst)
// Exit status: 0 on EXIT code 0, 1 otherwise / timeout.
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <vector>
#include "Vsoc_top.h"
#include "verilated.h"
#if VM_TRACE_VCD
#include "verilated_vcd_c.h"
#define TRACE_CLASS VerilatedVcdC
#define TRACE_DEFAULT "wave.vcd"
#elif VM_TRACE
#include "verilated_fst_c.h"
#define TRACE_CLASS VerilatedFstC
#define TRACE_DEFAULT "wave.fst"
#endif
#if VM_COVERAGE
#include "verilated_cov.h"
#endif

static long plusarg_long(VerilatedContext *ctx, const char *name, long dflt) {
    const char *m = ctx->commandArgsPlusMatch(name);
    if (!m || !*m) return dflt;
    const char *eq = strchr(m, '=');
    return eq ? strtol(eq + 1, nullptr, 0) : dflt;
}

int main(int argc, char **argv) {
    auto ctx = std::make_unique<VerilatedContext>();
    ctx->commandArgs(argc, argv);
    auto top = std::make_unique<Vsoc_top>(ctx.get());

    long max_cycles = plusarg_long(ctx.get(), "max_cycles", 20000000);
    long uart_div   = plusarg_long(ctx.get(), "uart_div", 867);
    long gpio0      = plusarg_long(ctx.get(), "gpio0", 0);
    bool leds       = ctx->commandArgsPlusMatch("leds")[0] != 0;
    uint32_t prev_gpio = 0;
    // +uart_load=<file.bin>: play "OSOC" + len + payload into UART RX at the
    // boot ROM's reset baud (BAUDDIV 867) — exercises the UART boot loader.
    std::vector<uint8_t> rxq;
    {
        const char *m = ctx->commandArgsPlusMatch("uart_load");
        const char *eq = (m && *m) ? strchr(m, '=') : nullptr;
        if (eq) {
            FILE *f = fopen(eq + 1, "rb");
            if (!f) { fprintf(stderr, "cannot open %s\n", eq + 1); return 2; }
            std::vector<uint8_t> pl;
            int c;
            while ((c = fgetc(f)) != EOF) pl.push_back((uint8_t)c);
            fclose(f);
            const char *magic = "OSOC";
            for (int i = 0; i < 4; i++) rxq.push_back((uint8_t)magic[i]);
            uint32_t n = pl.size();
            for (int i = 0; i < 4; i++) rxq.push_back((n >> (8 * i)) & 0xFF);
            rxq.insert(rxq.end(), pl.begin(), pl.end());
            printf("[tb] UART boot: sending %u-byte payload\n", n);
        }
    }
    size_t rx_pos = 0;
    long rx_bitclk = 0;
    int  rx_bit = -1;          // -1 idle gap, 0..9 frame bits
    const long RX_DIV = 868;

#if VM_TRACE
    std::unique_ptr<TRACE_CLASS> tfp;
    if (ctx->commandArgsPlusMatch("wave")[0]) {
        const char *wf = ctx->commandArgsPlusMatch("wave_file");
        const char *eq = (wf && *wf) ? strchr(wf, '=') : nullptr;
        ctx->traceEverOn(true);
        tfp = std::make_unique<TRACE_CLASS>();
        top->trace(tfp.get(), 99);
        tfp->open(eq ? eq + 1 : TRACE_DEFAULT);
    }
#endif

    top->clk = 0;
    top->rst_ni = 0;
    top->uart_rx_i = 1;
    top->gpio_i = 0;
    top->spi_miso_i = 0;

    // UART TX decoder state
    int  u_state = 0;          // 0 idle, 1 receiving
    long u_cnt = 0;
    int  u_bit = 0;
    int  u_byte = 0;
    int  prev_tx = 1;

    long cyc = 0;
    long exit_at = -1;
    int  rc = 1;
    for (; cyc < max_cycles; cyc++) {
        if (cyc == 10) top->rst_ni = 1;
        // board model (inputs sampled by the chip at the next edge)
        if (rx_pos < rxq.size() && cyc > 2000) {
            if (rx_bitclk == 0) {
                rx_bit++;
                if (rx_bit == 11) rx_bit = 0;            // 1 extra idle bit between frames
                rx_bitclk = RX_DIV;
                if (rx_bit == 10) rx_pos++;
            }
            rx_bitclk--;
            int b = rx_pos < rxq.size() ? rxq[rx_pos] : 0xFF;
            top->uart_rx_i = (rx_bit == 0) ? 0 : (rx_bit >= 1 && rx_bit <= 8) ? ((b >> (rx_bit - 1)) & 1) : 1;
        } else {
            top->uart_rx_i = 1;
        }
        top->spi_miso_i = top->spi_mosi_o;
        uint32_t go = top->gpio_o;
        top->gpio_i = (((go << 8) | (go >> 24)) & ~1u) | (gpio0 & 1);

        top->clk = 1;
        top->eval();
#if VM_TRACE
        if (tfp) tfp->dump((uint64_t)(cyc * 10));
#endif
        top->clk = 0;
        top->eval();
#if VM_TRACE
        if (tfp) tfp->dump((uint64_t)(cyc * 10 + 5));
#endif
        // UART TX decode (sample in the middle of each bit)
        int tx = top->uart_tx_o;
        if (u_state == 0) {
            if (prev_tx == 1 && tx == 0) { u_state = 1; u_cnt = (uart_div + 1) + (uart_div + 1) / 2; u_bit = 0; u_byte = 0; }
        } else if (--u_cnt == 0) {
            if (u_bit < 8) { u_byte |= tx << u_bit; u_bit++; u_cnt = uart_div + 1; }
            else { putchar(u_byte); fflush(stdout); u_state = 0; }
        }
        prev_tx = tx;

        if (leds && ((top->gpio_o ^ prev_gpio) & 0xFF) && u_state == 0) {
            char bar[8 * 4 + 1]; int k = 0;
            for (int b = 7; b >= 0; b--) {            // gpio_o[7] on the left
                const char *g = (top->gpio_o >> b) & 1 ? "\u25CF" : "\u25CB";
                for (const char *q = g; *q; q++) bar[k++] = *q;
            }
            bar[k] = 0;
            printf("  [gpio] cycle %7ld  leds[7:0] %s\n", cyc, bar);
            fflush(stdout);
        }
        if (u_state == 0) prev_gpio = top->gpio_o;

        if (top->sim_exit_valid && exit_at < 0) {
            exit_at = cyc;
            rc = top->sim_exit_code == 0 ? 0 : 1;
            printf("\n[tb] EXIT code=%u after %ld cycles\n", (unsigned)top->sim_exit_code, cyc);
        }
        // let the EXIT store itself retire through WB before stopping
        if (exit_at >= 0 && cyc >= exit_at + 4) break;
    }
    if (exit_at < 0) printf("\n[tb] TIMEOUT after %ld cycles\n", cyc);
    top->final();
#if VM_TRACE
    if (tfp) tfp->close();
#endif
#if VM_COVERAGE
    {
        const char *cov = ctx->commandArgsPlusMatch("cov");
        const char *eq = cov ? strchr(cov, '=') : nullptr;
        ctx->coveragep()->write(eq ? eq + 1 : "coverage.dat");
    }
#endif
    return rc;
}
