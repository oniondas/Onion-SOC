// board.cpp — the "virtual board" around the real OnionSoC RTL, for the browser.
//
// What is real and what is board:
//   * soc_top is the unmodified SystemVerilog RTL, compiled by Verilator into a
//     cycle-accurate C++ model, and then to WebAssembly by Emscripten. Every
//     instruction, cache miss, bus transfer and peripheral bit comes from it.
//   * This file only models what sits *outside* the chip on a PCB, and it only
//     talks to the chip through its top-level pins (gpio_i/o, uart_rx/tx,
//     spi_*), exactly like copper traces would:
//       - 8 LEDs on gpio_o[7:0], two 7-segment digits on gpio_o[23:8]
//       - 8 slide switches on gpio_i[15:8], 2 push buttons on gpio_i[17:16],
//         boot strap gpio_i[0] tied low (boot from SRAM)
//       - a USB-UART bridge at 115200 8N1 with its own baud clock
//       - a 2-channel 12-bit SPI DAC (MCP4922-style frame) on the SPI pins
//       - v2: an RGB LED on pwm_o[2:0] (the board low-pass filters it: the
//         brightness shown is the measured duty cycle of each pin)
//       - v2: a 24C02-style 256-byte I2C EEPROM at address 0x50 on the
//         open-drain SCL/SDA pins (wired-AND with pull-ups). It is on the
//         board, so it keeps its contents across chip resets (watchdog)
//       - v2: JTAG pins idle (TCK 0, TMS 1)
//   * The firmware image is preloaded into SRAM with the RTL's own $readmemh
//     back door (+sram=...), the same way the project's Verilator testbench does.
//   * A few internal nets (interrupt lines, accelerator busy, the instruction in
//     write-back, instret) are read for display only, via Verilator's public
//     access (probes.vlt). Nothing is ever written into the chip except pins.
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <memory>
#include <string>
#include <vector>
#include "Vsoc_top.h"
#include "Vsoc_top___024root.h"
#include "verilated.h"

double sc_time_stamp() { return 0; }

namespace {

std::unique_ptr<VerilatedContext> ctx;
std::unique_ptr<Vsoc_top> top;

uint64_t cyc = 0;
double   f_clk = 40e6;
double   bit_cycles = 40e6 / 115200.0;   // UART bit time in chip clocks (board's own baud clock)

uint32_t sw_in = 0, btn_in = 0;
int      exited = 0;
uint32_t exit_code = 0;

// ---- pin/probe event log (only changes are recorded) ----
// word layout (see ui): 0-7 LED, 8 uart_tx, 9 uart_rx, 10 sck, 11 mosi, 12 cs_n,
// 13 irq_mtip, 14 irq_meip, 15 acc_busy, 16-23 SW, 24-25 BTN, 26 irq_gpio, 27 irq_uart,
// v2: 28 pwm_o[0], 29 i2c SCL line, 30 i2c SDA line, 31 chip reset
const size_t EV_MAX = 1 << 20;
std::vector<uint32_t> ev;        // triples: cyc_lo, cyc_hi, word
uint32_t last_word = 0xFFFFFFFF;
int ev_overflow = 0;

// ---- DAC ----
uint32_t dac_sh = 0; int dac_bits = 0; int prev_sck = 0, prev_cs = 1;
uint32_t dac_val[2] = {0, 0};
std::vector<uint32_t> dac_ev;    // quads: cyc_lo, cyc_hi, ch, val

// ---- UART terminal (board side) ----
std::vector<uint8_t> rxq; size_t rx_pos = 0;
bool rx_active = false; double rx_t0 = 0; int rx_byte = 0;
int  tx_state = 0; double tx_t0 = 0; int tx_bit = 0, tx_byte = 0, prev_tx = 1;
std::string txout;
uint32_t framing_errors = 0;

// ---- v2: I2C EEPROM (24C02-style, address 0x50), keeps contents across chip resets ----
struct I2cEeprom {
    uint8_t mem[256];
    int mode = 0;          // 0 idle, 1 rx, 2 ack_out, 3 tx, 4 ack_in
    int cnt = 0, sh = 0, byte = 0, ack_in = 1;
    bool first = true, reading = false, next_tx = false, ptr_next = false, sda_low = false;
    uint8_t ptr = 0;
    int pscl = 1, psda = 1;
    uint32_t writes = 0, reads = 0;
    void erase() { memset(mem, 0xFF, sizeof mem); writes = reads = 0; mode = 0; sda_low = false; pscl = psda = 1; }
    void tx_bit() { sda_low = !((byte >> (7 - cnt)) & 1); }
    void step(int scl, int sda) {
        if (scl && pscl && psda != sda) {                       // START / STOP
            sda_low = false;
            if (!sda) { mode = 1; cnt = 0; sh = 0; first = true; } else mode = 0;
        } else if (scl && !pscl) {                              // rising: sample
            if (mode == 1) { sh = ((sh << 1) | sda) & 0xFF; cnt++; }
            else if (mode == 4) ack_in = sda;
        } else if (pscl && !scl) {                              // falling: drive
            if (mode == 1 && cnt == 8) {
                bool ok;
                if (first) {
                    ok = (sh >> 1) == 0x50; first = false; reading = sh & 1;
                    next_tx = ok && reading; ptr_next = ok && !reading;
                } else {
                    ok = !reading;
                    if (ptr_next) { ptr = (uint8_t)sh; ptr_next = false; }
                    else { mem[ptr++] = (uint8_t)sh; writes++; }
                    next_tx = false;
                }
                sda_low = ok; mode = ok ? 2 : 0;
            } else if (mode == 2) {
                sda_low = false; cnt = 0; sh = 0;
                if (next_tx) { byte = mem[ptr++]; reads++; mode = 3; tx_bit(); } else mode = 1;
            } else if (mode == 3) {
                if (++cnt < 8) tx_bit(); else { sda_low = false; mode = 4; }
            } else if (mode == 4) {
                if (ack_in == 0) { byte = mem[ptr++]; reads++; cnt = 0; mode = 3; tx_bit(); } else mode = 0;
            }
        }
        pscl = scl; psda = sda;
    }
} eeprom;

// ---- v2: PWM duty (RGB LED) accumulated since the last read; chip reset counter ----
uint32_t pwm_hi[4] = {0, 0, 0, 0}, pwm_n = 0;
uint32_t chip_resets = 0; int prev_rst = 0;

// ---- probes ----
uint64_t last_instret = 0;
uint32_t last_pc = 0, last_instr = 0;
const size_t TRACE_MAX = 3 * 256;      // ring of the last 256 retired instructions (cycle, pc, instr)
uint32_t trace[TRACE_MAX]; size_t trace_n = 0;

template <class W> uint32_t wide_bits(const W &q, int lo, int n) {
    uint64_t v = ((uint64_t)q[(lo >> 5) + 1 < 4 ? (lo >> 5) + 1 : 3] << 32) | q[lo >> 5];
    v >>= (lo & 31);
    return (uint32_t)(n == 32 ? v : v & ((1ull << n) - 1));
}

inline uint32_t probe_word() {
    auto *r = top->rootp;
    uint32_t w = 0;
    w |= top->gpio_o & 0xFF;
    w |= (uint32_t)(top->uart_tx_o & 1) << 8;
    w |= (uint32_t)(top->uart_rx_i & 1) << 9;
    w |= (uint32_t)(top->spi_sck_o & 1) << 10;
    w |= (uint32_t)(top->spi_mosi_o & 1) << 11;
    w |= (uint32_t)(top->spi_cs_n_o & 1) << 12;
    w |= (uint32_t)(r->soc_top__DOT__irq_mtip & 1) << 13;
    w |= (uint32_t)(r->soc_top__DOT__irq_meip & 1) << 14;
    w |= (uint32_t)(r->soc_top__DOT__u_acc__DOT__busy_q & 1) << 15;
    w |= (sw_in & 0xFF) << 16;
    w |= (btn_in & 3) << 24;
    w |= (uint32_t)(r->soc_top__DOT__irq_gpio & 1) << 26;
    w |= (uint32_t)(r->soc_top__DOT__irq_uart & 1) << 27;
    w |= (uint32_t)(top->pwm_o & 1) << 28;                       // v2 pins
    w |= (uint32_t)(top->i2c_scl_i & 1) << 29;
    w |= (uint32_t)(top->i2c_sda_i & 1) << 30;
    w |= (uint32_t)(r->soc_top__DOT__rst & 1) << 31;             // chip reset (probe)
    return w;
}

inline void log_word(uint32_t w) {
    if (w == last_word) return;
    last_word = w;
    if (ev.size() >= EV_MAX * 3) { ev_overflow = 1; return; }
    ev.push_back((uint32_t)cyc); ev.push_back((uint32_t)(cyc >> 32)); ev.push_back(w);
}

void one_cycle() {
    // ---- drive chip inputs (board -> pins), sampled at the next rising edge
    top->gpio_i = ((sw_in & 0xFF) << 8) | ((btn_in & 3) << 16);   // bit 0: boot strap = 0
    // UART RX line from the terminal, 8N1, own baud clock
    int rxline = 1;
    if (!rx_active && rx_pos < rxq.size()) { rx_active = true; rx_t0 = (double)cyc; rx_byte = rxq[rx_pos]; }
    if (rx_active) {
        int bit = (int)(((double)cyc - rx_t0) / bit_cycles);
        if (bit == 0) rxline = 0;
        else if (bit <= 8) rxline = (rx_byte >> (bit - 1)) & 1;
        else if (bit >= 10) { rx_active = false; rx_pos++; }   // 1 stop bit + 1 idle bit
        if (rx_pos == rxq.size() && !rx_active) { rxq.clear(); rx_pos = 0; }
    }
    top->uart_rx_i = rxline;
    top->spi_miso_i = 0;
    {   // I2C: open drain, pull-ups; the chip pulls low via *_oe, the EEPROM via sda_low
        int scl = !top->i2c_scl_oe;
        int sda = !top->i2c_sda_oe && !eeprom.sda_low;
        top->i2c_scl_i = scl;
        top->i2c_sda_i = sda;
        eeprom.step(scl, sda);
    }
    top->jtag_tck = 0; top->jtag_tms = 1; top->jtag_tdi = 0;

    top->clk = 1; top->eval();
    top->clk = 0; top->eval();
    cyc++;

    // ---- observe chip outputs (pins -> board)
    // UART TX: falling edge = start bit; sample mid-bit with the terminal's clock
    int tx = top->uart_tx_o & 1;
    double now = (double)cyc;
    if (tx_state == 0) {
        if (prev_tx == 1 && tx == 0) { tx_state = 1; tx_t0 = now; tx_bit = 0; tx_byte = 0; }
    } else {
        double t_sample = tx_t0 + bit_cycles * (1.5 + tx_bit);
        if (now >= t_sample) {
            if (tx_bit < 8) { tx_byte |= tx << tx_bit; tx_bit++; }
            else {
                if (tx == 1) txout.push_back((char)tx_byte); else framing_errors++;
                tx_state = 0;
            }
        }
    }
    prev_tx = tx;

    // SPI DAC: CS low frames, shift on SCK rising (mode 0), latch on CS rising.
    int sck = top->spi_sck_o & 1, cs = top->spi_cs_n_o & 1;
    if (prev_cs == 1 && cs == 0) { dac_sh = 0; dac_bits = 0; }
    if (cs == 0 && prev_sck == 0 && sck == 1) { dac_sh = (dac_sh << 1) | (top->spi_mosi_o & 1); dac_bits++; }
    if (prev_cs == 0 && cs == 1 && dac_bits == 16) {
        int ch = (dac_sh >> 15) & 1;
        uint32_t v = dac_sh & 0xFFF;
        if (dac_sh & 0x1000) {                    // /SHDN = 1 -> output active
            dac_val[ch] = v;
            if (dac_ev.size() < (1 << 20)) {
                dac_ev.push_back((uint32_t)cyc); dac_ev.push_back((uint32_t)(cyc >> 32));
                dac_ev.push_back(ch); dac_ev.push_back(v);
            }
        }
    }
    prev_sck = sck; prev_cs = cs;

    // RGB LED: duty cycle of each PWM pin
    for (int k = 0; k < 4; k++) pwm_hi[k] += (top->pwm_o >> k) & 1;
    pwm_n++;
    // chip-wide reset (watchdog bite or debugger ndmreset), seen on the internal reset net
    int r = top->rootp->soc_top__DOT__rst & 1;
    if (r && !prev_rst && cyc > 20) chip_resets++;
    prev_rst = r;

    // retirement probe: when minstret advances, the instruction in WB retired
    uint64_t ir = top->rootp->soc_top__DOT__u_core__DOT__u_csr__DOT__minstret_q;
    uint32_t w = probe_word();
    if (ir != last_instret) {
        last_instret = ir;
        const auto &q = top->rootp->soc_top__DOT__u_core__DOT__w_q;   // mem_wb_t, 103 bits
        last_pc    = wide_bits(q, 70, 32);
        last_instr = wide_bits(q, 38, 32);
        { size_t k = (trace_n % (TRACE_MAX / 3)) * 3; trace[k] = (uint32_t)cyc; trace[k + 1] = last_pc; trace[k + 2] = last_instr; trace_n++; }
    }
    log_word(w);

    if (top->sim_exit_valid && !exited) { exited = 1; exit_code = top->sim_exit_code; }
}

}  // namespace

extern "C" {

// (Re)build the chip with a firmware image (hex file in the in-memory FS) at a
// given board clock. Equivalent to power-on: every flop starts from reset.
int sim_load(const char *hexpath, double fclk_hz) {
    top.reset(); ctx.reset();
    ctx = std::make_unique<VerilatedContext>();
    std::string arg = std::string("+sram=") + hexpath;
    const char *argv[] = {"onion", arg.c_str()};
    ctx->commandArgs(2, argv);
    top = std::make_unique<Vsoc_top>(ctx.get());
    f_clk = fclk_hz; bit_cycles = fclk_hz / 115200.0;
    cyc = 0; exited = 0; exit_code = 0; last_instret = 0; last_pc = last_instr = 0; trace_n = 0;
    ev.clear(); dac_ev.clear(); last_word = 0xFFFFFFFF; ev_overflow = 0;
    rxq.clear(); rx_pos = 0; rx_active = false; tx_state = 0; prev_tx = 1; txout.clear();
    dac_val[0] = dac_val[1] = 0; prev_sck = 0; prev_cs = 1; dac_bits = 0;
    eeprom.erase(); memset(pwm_hi, 0, sizeof pwm_hi); pwm_n = 0; chip_resets = 0; prev_rst = 0;
    top->clk = 0; top->rst_ni = 0; top->uart_rx_i = 1; top->gpio_i = 0; top->spi_miso_i = 0;
    top->eval();
    for (int i = 0; i < 10; i++) one_cycle();   // power-on reset held for 10 clocks
    top->rst_ni = 1;
    return 0;
}

// Run up to n clock cycles. Stops early if the firmware writes the sim EXIT register.
uint32_t sim_run(uint32_t n) {
    uint32_t i = 0;
    for (; i < n && !exited; i++) one_cycle();
    return i;
}

void   sim_set_inputs(uint32_t sw, uint32_t btn) { sw_in = sw; btn_in = btn; }
void   sim_uart_send(uint32_t b) { rxq.push_back((uint8_t)b); }
double sim_cycle() { return (double)cyc; }
uint32_t sim_gpio_o() { return top->gpio_o; }
uint32_t sim_exited() { return exited; }
uint32_t sim_exit_code() { return exit_code; }
uint32_t sim_framing_errors() { return framing_errors; }
uint32_t sim_dac(int ch) { return dac_val[ch & 1]; }

// write-back stage: instruction that retires this cycle (display only)
uint32_t sim_last_pc() { return last_pc; }
uint32_t sim_last_instr() { return last_instr; }
uint32_t *sim_trace_ptr() { return trace; }
uint32_t sim_trace_len() { return (uint32_t)trace_n; }
double sim_instret() { return (double)top->rootp->soc_top__DOT__u_core__DOT__u_csr__DOT__minstret_q; }

// UART bytes decoded since the last call
static std::string tx_copy;
const char *sim_uart_take() { tx_copy.swap(txout); txout.clear(); return tx_copy.c_str(); }
uint32_t sim_uart_take_len() { return (uint32_t)tx_copy.size(); }

// pin/probe change log since the last call (consumer copies it out, then calls clear)
uint32_t *sim_ev_ptr() { return ev.data(); }
uint32_t sim_ev_len() { return (uint32_t)ev.size(); }
uint32_t *sim_dac_ptr() { return dac_ev.data(); }
uint32_t sim_dac_len() { return (uint32_t)dac_ev.size(); }
uint32_t sim_ev_overflow() { return ev_overflow; }
// v2: PWM duty per channel in 1/10000 since the last call (call once per frame)
static uint32_t duty_copy[4];
uint32_t *sim_pwm_duty() {
    for (int k = 0; k < 4; k++) { duty_copy[k] = pwm_n ? (uint32_t)((uint64_t)pwm_hi[k] * 10000 / pwm_n) : 0; pwm_hi[k] = 0; }
    pwm_n = 0;
    return duty_copy;
}
uint8_t *sim_eeprom_ptr() { return eeprom.mem; }
uint32_t sim_eeprom_writes() { return eeprom.writes; }
uint32_t sim_eeprom_reads() { return eeprom.reads; }
uint32_t sim_chip_resets() { return chip_resets; }
uint32_t sim_wdt_count() { return top->rootp->soc_top__DOT__u_wdt__DOT__cnt_q; }
uint32_t sim_wdt_load() { return top->rootp->soc_top__DOT__u_wdt__DOT__load_q; }
uint32_t sim_wdt_en() { return top->rootp->soc_top__DOT__u_wdt__DOT__ctrl_q & 1; }

void sim_ev_clear() { ev.clear(); dac_ev.clear(); ev_overflow = 0; trace_n = 0; }

}
