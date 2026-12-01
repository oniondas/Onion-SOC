// sim_main.cpp — Verilator system testbench for OnionSoC
//
// Runs soc_top until the sim-control EXIT register is written or +max_cycles
// is reached. Also models the board around the chip:
//   * UART RX line idle-high; UART TX decoded at +uart_div (clocks/bit − 1)
//     and printed to stdout
//   * SPI MOSI looped back to MISO (loop-back test of the SPI master)
//   * GPIO inputs = GPIO outputs rotated by 8 (loop-back for the demo),
//     except bit 0 which comes from +gpio0 (boot-mode strap, default 0)
//   * I2C: wired-AND SCL/SDA with a 24C02-style EEPROM target at address 0x50
//     (v2; same behaviour as model/i2c_model.py MemTarget, no clock stretching)
//   * PWM: counts high cycles of pwm_o[0]/pwm_n_o[0] and any cycle where both
//     pins of channel 0 are active ("shoot-through"); printed at exit (v2)
//   * +jtag_rbb=<port>: JTAG pins driven by an OpenOCD "remote_bitbang" client
//     over TCP (v2 debug). One bit-bang command is applied per SoC clock, so
//     TCK runs at most at f_clk/2 and is asynchronous-looking to the DTM.
//   * +leds: print gpio_o[7:0] as a row of LEDs whenever it changes
//   * +wave (build with TRACE=1): dump every signal to +wave_file (default wave.vcd/.fst)
// Exit status: 0 on EXIT code 0, 1 otherwise / timeout.
#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/socket.h>
#include <unistd.h>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <string>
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

// ---- bit-level I2C EEPROM target (24C02-like): ptr write, auto-increment read
struct I2cEeprom {
    uint8_t mem[256];
    int addr = 0x50;
    int mode = 0;          // 0 idle, 1 rx, 2 ack_out, 3 tx, 4 ack_in
    int cnt = 0, sh = 0, byte = 0, ack_in = 1;
    bool first = true, reading = false, next_tx = false, sda_low = false;
    uint8_t ptr = 0;
    int pscl = 1, psda = 1;
    long bytes_rx = 0, bytes_tx = 0;
    I2cEeprom() { for (int i = 0; i < 256; i++) mem[i] = (uint8_t)(i * 7 + 3); }
    void tx_bit() { sda_low = !((byte >> (7 - cnt)) & 1); }
    void step(int scl, int sda) {
        if (scl && pscl && psda != sda) {                       // START / STOP
            sda_low = false;
            if (!sda) { mode = 1; cnt = 0; sh = 0; first = true; }
            else mode = 0;
        } else if (scl && !pscl) {                              // rising: sample
            if (mode == 1) { sh = ((sh << 1) | sda) & 0xFF; cnt++; }
            else if (mode == 4) ack_in = sda;
        } else if (pscl && !scl) {                              // falling: drive
            if (mode == 1 && cnt == 8) {
                bool ok;
                if (first) {                    // address byte
                    ok = (sh >> 1) == addr;
                    first = false;
                    reading = sh & 1;
                    next_tx = ok && reading;
                    ptr_next = ok && !reading;  // a write frame starts with the pointer
                } else {                        // data byte of a write frame
                    ok = !reading;
                    if (ptr_next) { ptr = (uint8_t)sh; ptr_next = false; }
                    else { mem[ptr++] = (uint8_t)sh; bytes_rx++; }
                    next_tx = false;
                }
                sda_low = ok; mode = ok ? 2 : 0;
            } else if (mode == 2) {
                sda_low = false; cnt = 0; sh = 0;
                if (next_tx) { byte = mem[ptr++]; bytes_tx++; mode = 3; tx_bit(); }
                else mode = 1;
            } else if (mode == 3) {
                if (++cnt < 8) tx_bit(); else { sda_low = false; mode = 4; }
            } else if (mode == 4) {
                if (ack_in == 0) { byte = mem[ptr++]; bytes_tx++; cnt = 0; mode = 3; tx_bit(); }
                else mode = 0;
            }
        }
        pscl = scl; psda = sda;
    }
    bool ptr_next = false;
};

// ---- OpenOCD remote_bitbang server (protocol: '0'..'7' = write {tck,tms,tdi},
// 'R' = read TDO, 'r'..'u' = reset lines (ignored), 'B'/'b' = LED, 'Q' = quit)
struct RemoteBitbang {
    int lfd = -1, cfd = -1;
    char buf[4096]; int n = 0, pos = 0;
    std::string out;
    bool quit = false;
    long cmds = 0;
    bool start(int port) {
        lfd = socket(AF_INET, SOCK_STREAM, 0);
        int one = 1;
        setsockopt(lfd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
        sockaddr_in a{}; a.sin_family = AF_INET; a.sin_port = htons(port);
        a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        if (bind(lfd, (sockaddr *)&a, sizeof a) < 0 || listen(lfd, 1) < 0) { perror("rbb"); return false; }
        fcntl(lfd, F_SETFL, O_NONBLOCK);
        printf("[tb] JTAG remote_bitbang listening on 127.0.0.1:%d\n", port); fflush(stdout);
        return true;
    }
    void flush() {
        if (cfd >= 0 && !out.empty()) {
            ssize_t w = write(cfd, out.data(), out.size());
            if (w > 0) out.erase(0, w);
        }
    }
    // apply at most one pin-changing command; returns after it
    void step(uint8_t &tck, uint8_t &tms, uint8_t &tdi, int tdo) {
        if (cfd < 0) {
            if (lfd < 0) return;
            cfd = accept(lfd, nullptr, nullptr);
            if (cfd < 0) return;
            fcntl(cfd, F_SETFL, O_NONBLOCK);
            int one = 1; setsockopt(cfd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
            printf("[tb] JTAG client connected\n"); fflush(stdout);
        }
        while (true) {
            if (pos == n) {
                flush();
                n = read(cfd, buf, sizeof buf); pos = 0;
                if (n == 0) { close(cfd); cfd = -1; n = 0; printf("[tb] JTAG client left\n"); return; }
                if (n < 0) { n = 0; return; }
            }
            char c = buf[pos++];
            cmds++;
            if (c >= '0' && c <= '7') { int v = c - '0'; tck = (v >> 2) & 1; tms = (v >> 1) & 1; tdi = v & 1; return; }
            if (c == 'R') { out.push_back(tdo ? '1' : '0'); if (out.size() > 512) flush(); continue; }
            if (c == 'Q') { quit = true; flush(); return; }
            // 'B','b','r','s','t','u': nothing to do
        }
    }
};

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
    top->i2c_scl_i = 1;
    top->i2c_sda_i = 1;
    top->jtag_tck = 0; top->jtag_tms = 1; top->jtag_tdi = 0;
    RemoteBitbang rbb;
    long rbb_port = plusarg_long(ctx.get(), "jtag_rbb", 0);
    if (rbb_port && !rbb.start((int)rbb_port)) return 2;
    I2cEeprom eep;
    // PWM ch0: widths of high-side pulses, low-side pulses and of the gaps where
    // neither pin is active (dead time); any overlap counts. The first and last
    // pulse of each kind are cut by enable/disable and are dropped in the report.
    long pwm_both = 0, ph_len = 0, pl_len = 0, gap_len = 0;
    std::vector<long> ph_w, pl_w, gap_w;
    int  prev_p = 0, prev_n = 0;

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
        if (rbb_port) {
            uint8_t tck = top->jtag_tck, tms = top->jtag_tms, tdi = top->jtag_tdi;
            rbb.step(tck, tms, tdi, top->jtag_tdo);
            top->jtag_tck = tck; top->jtag_tms = tms; top->jtag_tdi = tdi;
            if (rbb.quit) { printf("\n[tb] JTAG client sent Q after %ld cycles\n", cyc); rc = 0; break; }
        }
        {   // I2C wired-AND: chip pulls low via *_oe, the EEPROM via sda_low
            int scl = !top->i2c_scl_oe;
            int sda = !top->i2c_sda_oe && !eep.sda_low;
            top->i2c_scl_i = scl;
            top->i2c_sda_i = sda;
            eep.step(scl, sda);
        }
        {
            int p = top->pwm_o & 1, n = top->pwm_n_o & 1;
            pwm_both += p & n;
            if (p) ph_len++; else if (prev_p) { ph_w.push_back(ph_len); ph_len = 0; }
            if (n) pl_len++; else if (prev_n) { pl_w.push_back(pl_len); pl_len = 0; }
            if (!p && !n) gap_len++;
            else if (gap_len) { if (!ph_w.empty()) gap_w.push_back(gap_len); gap_len = 0; }
            prev_p = p; prev_n = n;
        }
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
    if (exit_at < 0 && !rbb.quit) printf("\n[tb] TIMEOUT after %ld cycles\n", cyc);
    printf("[tb] i2c eeprom: %ld bytes written, %ld bytes read\n", eep.bytes_rx, eep.bytes_tx);
    auto rng = [](const std::vector<long> &v, long &mn, long &mx) {
        mn = 1L << 40; mx = 0;
        for (size_t i = 1; i + 1 < v.size(); i++) { mn = std::min(mn, v[i]); mx = std::max(mx, v[i]); }
        return v.size() > 2 ? (long)v.size() - 2 : 0L;
    };
    if (ph_w.size() > 2) {
        long a0, a1, b0, b1, g0, g1;
        long na = rng(ph_w, a0, a1), nb = rng(pl_w, b0, b1), ng = rng(gap_w, g0, g1);
        printf("[tb] pwm ch0 (interior pulses): %ld high %ld..%ld clk, %ld low-side %ld..%ld clk, "
               "%ld dead gaps %ld..%ld clk, overlap %ld clk\n", na, a0, a1, nb, b0, b1, ng, g0, g1, pwm_both);
    }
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
