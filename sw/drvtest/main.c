// main.c — driver-layer system test (firmware half of tb/cocotb_sys/test_drivers.py)
//
// Every section prints a marker line "@NAME ..." on the simulator console. The
// cocotb bench waits for the marker, then plays its part (sends UART bytes,
// answers as an SPI slave or I2C EEPROM, pulses a GPIO pin, measures PWM pins)
// and checks the pins independently of what the firmware reports.
// The firmware checks what it can see itself and prints [PASS]/[FAIL] lines.
//
// The watchdog section resets the chip twice; the watchdog's CAUSE register
// (which survives its own reset) tells main() where to continue.
//
// make BOARD=1 builds the same test for the Arty board (fpga/arty): the console
// is the real UART, and the bench's pin models are replaced by the loopbacks in
// arty_top.sv (gpio_i = rotl(gpio_o, 8), MISO = MOSI, I2C pulled up with no
// device) and by the host loader (fpga/arty/host/osoc_run.py --send) for UART RX.
// SOC_CLK_HZ stays at 100 MHz on purpose: every check is in clock cycles, so the
// expected numbers are the simulation's; only the UART line rate scales with
// the real clock (divisor 867 -> f_clk / 868 Bd, the boot ROM's console rate).
#include <stdint.h>
#include "lib.h"
#include "drivers.h"

static int failures;
static void check(const char *what, int ok) {
    printf("  [%s] %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok) failures++;
}
static void spin(uint32_t n) { for (volatile uint32_t i = 0; i < n; i++) { } }
static void wait_cycles(uint32_t n) { uint32_t t = cycles(); while (cycles() - t < n) { } }
#ifdef BOARD
#define CONSOLE_BAUD 115200u            // divisor 867 at the nominal 100 MHz = the boot ROM's
#define HOST_WAIT    20000000u          // board: 200 ms nominal for the host to answer a marker
// After the line carried bytes at another rate (or binary data with no gaps),
// the host's receiver can stay out of step until it sees an idle line: give it
// 20 character times of silence.
static void host_resync(void) { uart_flush(); wait_cycles(20 * 8680); }
#else
#define CONSOLE_BAUD 20000000u
#define HOST_WAIT    0u
static void host_resync(void) { }
#endif

// ------------------------------------------------------------------ IRQ / CLIC
static volatile uint32_t log_buf[16], log_n;
static void logv(uint32_t v) { if (log_n < 16) log_buf[log_n++] = v; }
static int log_is(const uint32_t *w, uint32_t n) {
    if (log_n != n) return 0;
    for (uint32_t i = 0; i < n; i++) if (log_buf[i] != w[i]) return 0;
    return 1;
}
static void h24(void) { logv(24); }
static void h25(void) { logv(25); }
static void h26(void) { logv(26); }
static void h_hi(void) { logv(30); }
static void h_lo(void) {                // level 1: pends a level-6 interrupt and must be preempted
    logv(29);
    irq_pend(30);
    spin(20);
    logv(129);
}
static volatile uint32_t vec_hits;
static void __attribute__((interrupt("machine"))) h_vec(void) { vec_hits++; }

static void test_irq(void) {
    printf("@IRQ\n");
    // tail chaining: three pending at once, served in level order by one entry
    log_n = 0;
    irq_attach(24, h24, 2, IRQ_EDGE);
    irq_attach(25, h25, 5, IRQ_EDGE);
    irq_attach(26, h26, 2, IRQ_EDGE);
    uint32_t s = irq_save();
    irq_pend(24); irq_pend(25); irq_pend(26);
    uint32_t e0 = irq_entry_count;
    irq_restore(s);
    irq_global_enable();
    spin(30);
    { static const uint32_t w[] = {25, 26, 24};
      check("common entry: level 5 first, then id order within level 2", log_is(w, 3)); }
    check("three interrupts, one trap entry (tail chaining)", irq_entry_count - e0 == 1);
    // preemption through the common entry's mnxti loop (MIE re-enabled)
    log_n = 0;
    irq_attach(29, h_lo, 1, IRQ_EDGE);
    irq_attach(30, h_hi, 6, IRQ_EDGE);
    irq_pend(29);
    spin(40);
    { static const uint32_t w[] = {29, 30, 129};
      check("level 6 preempts a running level 1 handler", log_is(w, 3)); }
    // threshold
    log_n = 0;
    irq_set_threshold(5);
    irq_pend(25);                       // level 5: masked
    spin(20);
    check("threshold 5 masks a level 5 interrupt", log_n == 0);
    irq_clear_threshold();
    spin(20);
    check("taken once the threshold is cleared", log_n == 1 && log_buf[0] == 25);
    // hardware vectored
    irq_attach_vectored(27, h_vec, 3, IRQ_EDGE);
    irq_pend(27);
    spin(20);
    check("hardware-vectored handler ran once", vec_hits == 1);
    for (unsigned i = 24; i <= 30; i++) irq_detach(i);
}

// ------------------------------------------------------------------ timer
static volatile uint32_t ticks;
static void on_tick(void) { ticks++; gpio_toggle(1u << 9); }

static void test_timer(void) {
    printf("@TIMER\n");
    timer_init(1000000);                // 1 MHz at 100 MHz: PRESCALE 99
    check("1 MHz tick: PRESCALE 99, tick rate exact", TIMER_PRE == 99 && timer_tick_hz() == 1000000);
    uint32_t c0 = cycles();
    delay_us(50);
    uint32_t dc = cycles() - c0;
    printf("  delay_us(50) took %u cycles\n", dc);
    check("delay_us(50) = 5000..5200 cycles", dc >= 5000 && dc <= 5200);
    uint64_t t64 = timer_now();
    check("timer_now() 64-bit read is sane", (t64 >> 32) == 0 && (uint32_t)t64 > 0);
    // periodic alarm, 20 us, toggles GPIO 9: the bench measures the pin
    timer_init(0);                      // tick = clock: the bench sees exact cycles
    gpio_output(1u << 9);
    gpio_clear(1u << 9);
    ticks = 0;
    printf("@TIMER_PERIODIC 2000\n");
    timer_periodic(2000, on_tick, 4);
    while (ticks < 6) { }
    timer_cancel();
    check("periodic alarm fired 6 times", ticks == 6);
    // sleep: core clock off while waiting
    uint32_t m0 = timer_now32();
    c0 = cycles();
    timer_sleep_ticks(3000);
    uint32_t dm = timer_now32() - m0, dk = cycles() - c0;
    printf("  timer_sleep_ticks(3000): %u ticks elapsed, core clocked %u cycles\n", dm, dk);
    check("sleep lasted >= 3000 ticks with the core clock mostly off", dm >= 3000 && dk < 600);
}

// ------------------------------------------------------------------ GPIO
static volatile uint32_t gpio_hits;
static void on_pin4(unsigned pin) {
    gpio_set(1u << 8);                  // answer on pin 8: the bench measures the latency
    gpio_hits += pin == 4;
}

static void test_gpio(void) {
    gpio_output(0xFF00u);
    gpio_write(0xFF00u, 0xA500u);
    check("gpio_write sets exactly the masked bits", (GPIO_OUT & 0xFF00u) == 0xA500u);
    gpio_set(0x0100u); gpio_clear(0x8000u);
    check("gpio_set / gpio_clear", (GPIO_OUT & 0xFF00u) == 0x2500u);
    gpio_toggle(0x0F00u);
    check("gpio_toggle", (GPIO_OUT & 0xFF00u) == 0x2A00u);
    gpio_write(0xFF00u, 0);
    printf("@GPIO_IN\n");
#ifdef BOARD
    gpio_output(0xF0000000u);           // loopback: pins 4-7 read gpio_o[28:31]
    gpio_write(0xF0000000u, 0xA0000000u);
#endif
    wait_cycles(200);
    uint32_t in = gpio_read();
    check("gpio_read sees the bench's pattern on pins 4-7", (in & 0xF0u) == 0xA0u);
    gpio_hits = 0;
    gpio_irq_attach(4, on_pin4, 7);
    printf("@GPIO_IRQ\n");
    uint32_t t0 = cycles();
#ifdef BOARD
    gpio_write(0xF0000000u, 0);
    wait_cycles(50);
    for (int k = 0; k < 3; k++) {       // three rising edges on pin 4 from gpio_o[28]
        uint32_t h = gpio_hits, e0 = cycles();
        gpio_set(1u << 28);
        while (gpio_hits == h && cycles() - e0 < 10000) { }
        uint32_t lat = cycles() - e0;
        printf("  pin 4 edge -> callback: %u cycles (store, pad sync, CLIC, handler)\n", lat);
        gpio_clear(1u << 28);
        gpio_clear(1u << 8);
        wait_cycles(100);
    }
#else
    while (gpio_hits < 3 && cycles() - t0 < 200000) { if (GPIO_OUT & 0x100u) { wait_cycles(50); gpio_clear(1u << 8); } }
#endif
    (void)t0;
    gpio_irq_detach(4);
    check("three rising edges on pin 4, three callbacks", gpio_hits == 3);
}

// ------------------------------------------------------------------ UART
static uint8_t big[256];
static volatile int dma_done;
static void on_uart_dma(void *a, drv_err_t e) { (void)a; dma_done = e == DRV_OK ? 1 : -1; }

static void test_uart(void) {
    // 20 Mbaud at 100 MHz = 5 clocks per bit: the simulator's fast rate
    uart_config(115200, 0, 0);
    printf("  115200 Bd: BAUDDIV %u, error %d ppm\n", uart_bauddiv(), uart_baud_error_ppm());
    check("115200 Bd at 100 MHz: BAUDDIV 867, |error| < 100 ppm",
          UART_BAUDDIV == 867 && uart_baud_error_ppm() < 100 && uart_baud_error_ppm() > -100);
    check("300 Bd refused (divisor > 16 bits)", uart_config(300, 0, 0) == DRV_EINVAL);
    uart_config(20000000, 0, 0);
    int div4 = UART_BAUDDIV == 4;
    uart_config(CONSOLE_BAUD, 0, 0);    // board: back to the console rate before printing
    host_resync();
    check("20 Mbaud: BAUDDIV 4", div4);

    printf("@UART_POLL_TX\n");
    static const char msg[] = "polled hello from the UART driver";
    uart_write(msg, sizeof msg - 1);
    uart_flush();

    // polled RX while the CPU is busy: the 16-byte FIFO overflows
    printf("@UART_POLL_RX 64\n");
    wait_cycles(64 * 50 + 2000 + (HOST_WAIT ? HOST_WAIT + 64 * 8680 : 0));   // 64 frames, CPU "busy"
    int got = 0;
    while (uart_read_byte() >= 0) got++;
    int ovr = (UART_STATUS >> 4) & 1;
    UART_STATUS = 1u << 4;
    printf("  polled, busy CPU: received %d of 64, overrun flag %d\n", got, ovr);
    check("polled RX with a busy CPU keeps only the 16-byte FIFO", got == 16 && ovr);

    // interrupt RX into the ring: nothing lost while the CPU is busy
    uart_config(CONSOLE_BAUD, UART_RX_IRQ | UART_TX_IRQ, 3);
    irq_global_enable();
    printf("@UART_IRQ_RX 200\n");
    wait_cycles(200 * 50 + 3000 + (HOST_WAIT ? HOST_WAIT + 200 * 8680 : 0));
    got = (int)uart_read(big, sizeof big);
    int ok = got == 200;
    for (int i = 0; i < got; i++) ok &= big[i] == (uint8_t)(i * 37 + 11);
    printf("  IRQ ring, busy CPU: received %d of 200, dropped %u, %u interrupts\n", got,
           uart_stats.rx_dropped, uart_stats.irqs);
    check("IRQ RX: all 200 bytes, in order, none dropped", ok && uart_stats.rx_dropped == 0);
    printf("@UART_IRQ_TX 200\n");
    uart_write(big, 200);               // returns once queued
    uart_flush();
    host_resync();
    check("IRQ TX: 200-byte echo queued and sent (bench checks the line)", uart_tx_idle());

    printf("@UART_DMA_TX 100\n");
    for (int i = 0; i < 100; i++) big[i] = (uint8_t)(255 - i);
    dma_done = 0;
    uart_flush();                       // board: the marker line above is still in the TX ring,
                                        // and uart_write_dma refuses (DRV_EBUSY) until it drains
    drv_err_t de = uart_write_dma(big, 100, on_uart_dma, 0);
    check("uart_write_dma accepted", de == DRV_OK);
    if (de == DRV_OK) { while (!dma_done) { } }
    uart_flush();
    host_resync();
    check("DMA-fed TX completed", dma_done == 1);
    uart_config(CONSOLE_BAUD, 0, 0);
#ifdef BOARD
    printf("\n");                      // end the binary echo lines
#endif
}

// ------------------------------------------------------------------ SPI
static volatile int spi_done;
static void on_spi(void *a, drv_err_t e) { (void)a; (void)e; spi_done = 1; }

#ifdef BOARD
#define SPI_EXPECT(i) tx[i]             // MISO is wired to MOSI on the board
#else
#define SPI_EXPECT(i) (uint8_t)(0xC3 ^ ((i) * 29))   // the bench's SPI slave
#endif
static void test_spi(void) {
    uint32_t hz;
    spi_config(25000000, SPI_MODE0, &hz);
    check("25 MHz request clamps to f_clk/6 (CLKDIV 2)", SPI_CLKDIV == 2 && hz == 16666666);
    spi_config(1000000, SPI_MODE0, &hz);
    check("1 MHz: CLKDIV 49, exactly 1 MHz", SPI_CLKDIV == 49 && hz == 1000000);
    static const uint8_t tx[8] = {0x9F, 0x01, 0x80, 0x55, 0xAA, 0x3C, 0x00, 0xFF};
    uint8_t rx[8];
    for (unsigned mode = 0; mode < 8; mode++) {
        unsigned m = mode & 3, lsb = mode >> 2;
        spi_config(12500000, m | (lsb ? SPI_LSB_FIRST : 0), 0);
        printf("@SPI %u %u\n", m, lsb);
        spi_select();
        spi_xfer(tx, rx, 8);
        spi_deselect();
        int ok = 1;
        for (int i = 0; i < 8; i++) ok &= rx[i] == SPI_EXPECT(i);
        printf("  mode %u %s: rx %02x %02x .. %02x\n", m, lsb ? "LSB" : "MSB", rx[0], rx[1], rx[7]);
        check(lsb ? "polled transfer, LSB first: slave's bytes received" : "polled transfer: slave's bytes received", ok);
    }
    spi_config(12500000, SPI_MODE0, 0);
    printf("@SPI 0 0\n");
    irq_global_enable();
    spi_done = 0;
    spi_select();
    spi_xfer_async(tx, rx, 8, on_spi, 0, 3);
    while (!spi_done) { }
    spi_deselect();
    int ok = 1;
    for (int i = 0; i < 8; i++) ok &= rx[i] == SPI_EXPECT(i);
    check("interrupt-driven transfer: 8 bytes", ok);
}

// ------------------------------------------------------------------ I2C
static volatile int i2c_res = 1;
static void on_i2c(void *a, drv_err_t e) { (void)a; i2c_res = e; }

static void test_i2c(void) {
    uint32_t hz;
    i2c_config(100000, &hz);
    check("100 kHz at 100 MHz: PRESCALE 249 (99.7 kHz)", I2C_PRESCALE == 249 && hz == 99700);
    i2c_config(400000, &hz);
    check("400 kHz: PRESCALE 61 (398.4 kHz)", I2C_PRESCALE == 61 && hz == 398406);
    i2c_config(4000000, &hz);           // fast for the simulator
    printf("@I2C\n");
#ifdef BOARD
    // No I2C device on the Arty (lines only pulled up): every access must end in
    // a clean NACK with the bus released, polled and interrupt-driven.
    {
        static const uint8_t b3[3] = {1, 2, 3};
        check("board: probe 0x50 NACKs (no EEPROM fitted)", i2c_probe(0x50) == DRV_ENACK);
        check("board: write to 0x23 returns DRV_ENACK", i2c_write(0x23, b3, 3) == DRV_ENACK);
        check("board: bus free after the NACK", !(I2C_STATUS & (1u << 4)));
        irq_global_enable();
        i2c_res = 1;
        uint32_t t0 = cycles();
        i2c_transfer_async(0x50, b3, 1, 0, 0, on_i2c, 0, 3);
        while (i2c_res == 1 && cycles() - t0 < 1000000) { }
        check("board: async access NACKs through the callback", i2c_res == DRV_ENACK);
        return;
    }
#endif
    static const uint8_t page[9] = {0x40, 0xDE, 0xAD, 0xBE, 0xEF, 0x01, 0x23, 0x45, 0x67};
    check("probe 0x50 acks", i2c_probe(0x50) == DRV_OK);
    check("probe 0x23 nacks", i2c_probe(0x23) == DRV_ENACK);
    check("write 8 bytes at 0x40", i2c_write(0x50, page, 9) == DRV_OK);
    uint8_t ptr = 0x40, rd[8] = {0};
    check("register read: write pointer, repeated START, read 8", i2c_write_read(0x50, &ptr, 1, rd, 8) == DRV_OK);
    int ok = 1;
    for (int i = 0; i < 8; i++) ok &= rd[i] == page[i + 1];
    check("read back equals written", ok);
    check("write to an absent target returns DRV_ENACK", i2c_write(0x23, page, 3) == DRV_ENACK);
    check("bus free after the NACK", !(I2C_STATUS & (1u << 4)));
    // interrupt-driven
    irq_global_enable();
    uint8_t rd2[4] = {0};
    i2c_res = 1;
    ptr = 0x42;
    i2c_transfer_async(0x50, &ptr, 1, rd2, 4, on_i2c, 0, 3);
    while (i2c_res == 1) { }
    check("async register read: OK and right bytes", i2c_res == DRV_OK && rd2[0] == 0xBE && rd2[3] == 0x23);
    i2c_res = 1;
    i2c_transfer_async(0x23, page, 2, 0, 0, on_i2c, 0, 3);
    while (i2c_res == 1) { }
    check("async write to an absent target: DRV_ENACK", i2c_res == DRV_ENACK);
}

// ------------------------------------------------------------------ PWM
static volatile uint32_t pwm_periods;
static void on_period(void) { pwm_periods++; }

static void test_pwm(void) {
    uint32_t hz;
    pwm_config(20000, 0, &hz);
    check("20 kHz edge: PRESC 0, TOP 4999", PWM_PRESC == 0 && pwm_top() == 4999 && hz == 20000);
    pwm_config(50, 0, &hz);
    printf("  50 Hz: PRESC %u TOP %u -> %u Hz\n", PWM_PRESC, pwm_top(), hz);
    check("50 Hz edge: PRESC 30, TOP 64515", PWM_PRESC == 30 && pwm_top() == 64515);
    // 1 MHz edge, 30 % on ch0 with complementary output and 30 ns dead time
    pwm_config(1000000, 0, &hz);
    pwm_set_duty_permille(0, 300);
    pwm_deadtime_ns(30);
    pwm_channel(0, 1, PWM_CH_COMP);
    pwm_periods = 0;
    irq_global_enable();
    pwm_on_period(on_period, 2);
    printf("@PWM edge 100 30 3\n");
    pwm_start();
    while (pwm_periods < 12) { }
    pwm_stop();
    pwm_on_period(0, 0);
    check("period callback ran (>= 12 periods)", pwm_periods >= 12);
    // center-aligned 500 kHz, 25 % -> period 200 clocks, high 50
    pwm_channel(0, 0, 0);
    pwm_deadtime_ns(0);
    pwm_config(500000, 1, &hz);
    check("500 kHz center: TOP 100", pwm_top() == 100 && hz == 500000);
    pwm_set_duty_permille(1, 250);
    pwm_channel(1, 1, 0);
    printf("@PWM center 200 50 0\n");
    pwm_start();
    wait_cycles(3000);
    pwm_stop();
    pwm_channel(1, 0, 0);
    printf("@PWM_DONE\n");
}

// ------------------------------------------------------------------ DMA
static uint8_t dsrc[300] __attribute__((aligned(16)));
static uint8_t ddst[300] __attribute__((aligned(16)));
static volatile int dma_cb_res = 99;
static void on_dma(void *a, drv_err_t e) { (void)a; dma_cb_res = e; }

static void test_dma(void) {
    printf("@DMA\n");
    static const struct { int so, doff, n; } cases[] = {{0, 0, 256}, {2, 6, 130}, {1, 4, 77}, {3, 0, 1}};
    for (unsigned k = 0; k < 4; k++) {
        for (int i = 0; i < 300; i++) { dsrc[i] = (uint8_t)(i * 13 + k); ddst[i] = 0xEE; }
        // dsrc and ddst are now dirty in the D-cache: dma_memcpy must clean,
        // and must invalidate afterwards, or the comparison below reads stale data
        drv_err_t e = dma_memcpy(ddst + cases[k].doff, dsrc + cases[k].so, cases[k].n);
        int ok = e == DRV_OK;
        for (int i = 0; i < 300; i++) {
            int in = i >= cases[k].doff && i < cases[k].doff + cases[k].n;
            ok &= ddst[i] == (in ? dsrc[i - cases[k].doff + cases[k].so] : 0xEE);
        }
        printf("  memcpy %d bytes, src+%d dst+%d: %s\n", cases[k].n, cases[k].so, cases[k].doff, ok ? "ok" : "WRONG");
        check("dma_memcpy (cache-coherent, any alignment)", ok);
    }
    irq_global_enable();
    for (int i = 0; i < 300; i++) { dsrc[i] = (uint8_t)~i; ddst[i] = 0; }
    dma_cb_res = 99;
    dma_memcpy_async(1, ddst, dsrc, 256, on_dma, 0);
    while (dma_cb_res == 99) { }
    int ok = dma_cb_res == DRV_OK;
    for (int i = 0; i < 256; i++) ok &= ddst[i] == (uint8_t)~i;
    check("dma_memcpy_async: callback, data correct", ok);
    dma_start(0, (void *)0x30000000u, ddst, 4, DMA_SSIZE(2) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC);
    check("unmapped source: DRV_EBUS", dma_wait(0) == DRV_EBUS);
}

// ------------------------------------------------------------------ PMU
static volatile int alarm_fired;
static void on_alarm(void) { alarm_fired = 1; }

static void test_pmu(void) {
    printf("@PMU\n");
    timer_init(0);
    irq_global_enable();
    pmu_stats_reset();
    alarm_fired = 0;
    timer_alarm_at(timer_now() + 4000, on_alarm, 2);
    uint32_t c0 = cycles();
    PMU_WAIT_UNTIL(alarm_fired);
    uint32_t dc = cycles() - c0;
    pmu_stats_t st;
    pmu_stats(&st);
    printf("  PMU_WAIT_UNTIL: core clocked %u cycles, SLEEPCYC %u, wakes %u\n", dc, st.sleep_cycles, st.wakes);
    check("race-free sleep until the alarm: slept, woke once", alarm_fired && st.sleep_cycles > 3500 && st.wakes >= 1);
    // stop mode: PWM (stop domain) frozen, timer wakes it
    pwm_config(1000000, 0, 0);
    pwm_start();
    pmu_stats_reset();
    alarm_fired = 0;
    timer_alarm_at(timer_now() + 3000, on_alarm, 2);
    uint32_t p0 = PWM_COUNT;
    pmu_stop();
    uint32_t p1 = PWM_COUNT;
    pmu_stats(&st);
    printf("  stop: STOPCYC %u, PWM moved %u counts\n", st.stop_cycles, (p1 - p0) % 100);
    check("stop: clocks stopped >= 2500 cycles, timer woke us", alarm_fired && st.stop_cycles > 2500);
    pwm_stop();
    // clock gating: a gated block reads 0
    pmu_clock_disable(PMU_CLK_PWM);
    check("gated PWM reads 0", PWM_TOP == 0);
    pmu_clock_enable(PMU_CLK_PWM);
    check("ungated PWM reads its TOP again", PWM_TOP == 99);
}

// ------------------------------------------------------------------ watchdog
static volatile int warned;
static void on_warn(void) { warned = 1; }

int main(void) {
    irq_init();
    wdt_cause_t cause = wdt_reset_cause();
    if (cause == WDT_CAUSE_NONE) {
        printf("\n=== OnionSoC driver test ===\n");
        test_irq();
        test_timer();
        test_gpio();
        test_uart();
        test_spi();
        test_i2c();
        test_pwm();
        test_dma();
        test_pmu();
        printf("@WDT\n");
        host_resync();                  // board: a reset cutting a character off mid-frame
                                        // would garble the boot ROM's "OSOC" for the host
        // RAM survives the reset but crt0 clears .bss, so the failure count is
        // lost; the bench counts the [FAIL] lines itself.
        irq_global_enable();
        warned = 0;
        wdt_on_warning(3000, on_warn, 6);  // 3000 cycles of warning: room for the printf below
        wdt_start(6000, 0, WDT_F_LOCK);
        while (!warned) { }
#ifdef BOARD
        // A character still shifting out when the reset hits garbles the boot
        // ROM's "OSOC" for the host, so leave a note in the scratchpad instead
        // (crt0 clears .bss; the scratchpad keeps its contents across the reset).
        REG32(SPM_BASE + 0x1FF0u) = 0x5741524Eu;   // "WARN"
#else
        printf("  warning callback ran, now hanging\n");
#endif
        for (;;) { }
    }
    if (cause == WDT_CAUSE_TIMEOUT) {
        printf("  rebooted: cause TIMEOUT\n");
#ifdef BOARD
        check("warning callback ran before the reset (note in the scratchpad)",
              REG32(SPM_BASE + 0x1FF0u) == 0x5741524Eu);
        REG32(SPM_BASE + 0x1FF0u) = 0;
#endif
        check("watchdog timeout reset, cause read after reboot", 1);
        wdt_clear_cause();
        host_resync();
        // window: kick too early -> EARLY reset
        wdt_start(20000, 5000, WDT_F_WINDOW);
        wait_cycles(1000);
        wdt_kick();                     // COUNT ~19000 > WINDOW 5000: too early
        for (;;) { }
    }
    printf("  rebooted: cause %d\n", cause);
    check("early kick inside a closed window: EARLY reset", cause == WDT_CAUSE_EARLY);
    wdt_clear_cause();
    // a kick inside the window keeps it alive
    wdt_start(20000, 5000, WDT_F_WINDOW);
    for (int k = 0; k < 3; k++) {
        while (wdt_remaining() > 4000) { }
        wdt_kick();
    }
    int alive = wdt_reset_cause() == WDT_CAUSE_NONE;
    // Stop it before printing: the watchdog cannot be stopped once LOCKed, but
    // this one is not. (On the board printf waits for the UART, which takes far
    // longer than the 20000-cycle period: stopping it after the printf, as this
    // test first did, let it reset the chip in the middle of the last line.)
    WDT_CTRL = 0;
    check("three kicks inside the window, no reset", alive);
    printf("\nDRIVER TEST DONE: %d failure(s) after the last reset\n", failures);
    return failures;
}
