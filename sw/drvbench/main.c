// main.c — driver-layer benchmarks (run by tb/cocotb_sys/test_bench.py)
//
// Every result is printed as "#B <name> <value>" so the bench can collect it.
// All times are core clock cycles from mcycle (or mtime with PRESCALE 0, which
// counts the same clock). At 100 MHz one cycle is 10 ns.
//
//  1. per-call cost: raw register access vs the driver call doing the same job
//  2. transfers: polled vs interrupt vs DMA, for UART TX/RX, SPI, I2C, memcpy;
//     for each, the elapsed cycles and the share of the CPU left for other work
//  3. interrupt latency: CLINT mode (v1-style trap + claim) vs CLIC common entry
//     vs CLIC hardware vectoring, and timer compare -> handler
//  4. sleep while waiting: how many cycles the core is clocked during an
//     interrupt-driven transfer when main() sleeps instead of spinning
//
// How "free CPU" is measured: main() runs a work loop (`work++` until the
// transfer is done). First the loop runs alone for a fixed time to find its
// cost per iteration, K cycles. During a transfer, work_count * K is the time the
// loop actually got; divided by the elapsed time that is the free share. Polled
// transfers have no free time by construction (the CPU is the transfer).
//
// make BOARD=1 (Arty, fpga/arty): the UART is both the console and a device
// under test, so every line goes into a RAM buffer (console_redirect) and is
// printed at the boot ROM's console rate at the end. SOC_CLK_HZ stays at
// 100 MHz, so the configured divisors, and with them every cycle count, match
// the simulation; the line rates on the wire are scaled by f_clk / 100 MHz.
// UART RX and I2C need the bench's sender and EEPROM and are skipped; SPI uses
// the board's MOSI -> MISO loopback.
#include <stdint.h>
#include "lib.h"
#include "drivers.h"

#define B(name, v) printf("#B %s %u\n", name, (uint32_t)(v))
static void snprintf_u(char *out, const char *a, const char *b) {   // out = a + b
    while (*a) *out++ = *a++;
    while (*b) *out++ = *b++;
    *out = 0;
}

// ------------------------------------------------------------ work loop
static volatile uint32_t done_flag;
static volatile uint32_t work;
static uint32_t k_x1000;                 // cycles per work iteration, x1000

static void __attribute__((noinline)) work_until_done(void) {
    while (!done_flag) work++;
}
static void calibrate(void) {
    // Run the loop for a fixed number of iterations with nothing else going on.
    uint32_t c = 0;
    for (int pass = 0; pass < 2; pass++) {         // pass 0 only warms the I-cache
        work = 0;
        done_flag = 0;
        uint32_t c0 = cycles();
        while (work < 20000) work++;
        c = cycles() - c0;
    }
    k_x1000 = (uint32_t)((uint64_t)c * 1000 / 20000);
    B("work_loop_cycles_x1000", k_x1000);
}
static uint32_t free_pct_x10(uint32_t w, uint32_t elapsed) {
    // share of `elapsed` the work loop ran, in per mille: w * K / elapsed * 1000
    return (uint32_t)((uint64_t)w * k_x1000 / elapsed);
}
static void cb_done(void *a, drv_err_t e) { (void)a; (void)e; done_flag = 1; }

// ------------------------------------------------------------ 1. per-call cost
#define N_CALL 64
static void bench_calls(void) {
    gpio_output(0xFF00);
    uint32_t c0, c;
    // GPIO set: the driver function is a static inline store, identical code
    c0 = cycles(); for (int i = 0; i < N_CALL; i++) GPIO_SET = 1u << 8; c = cycles() - c0;
    B("call_gpio_set_raw_x100", c * 100 / N_CALL);
    c0 = cycles(); for (int i = 0; i < N_CALL; i++) gpio_set(1u << 8); c = cycles() - c0;
    B("call_gpio_set_drv_x100", c * 100 / N_CALL);
    c0 = cycles(); for (int i = 0; i < N_CALL; i++) GPIO_OUT ^= 1u << 9; c = cycles() - c0;
    B("call_gpio_toggle_raw_x100", c * 100 / N_CALL);
    c0 = cycles(); for (int i = 0; i < N_CALL; i++) gpio_toggle(1u << 9); c = cycles() - c0;
    B("call_gpio_toggle_drv_x100", c * 100 / N_CALL);
    // 64-bit timer read: two loads (racy) vs the hi-lo-hi driver read
    volatile uint64_t sink;
    c0 = cycles(); for (int i = 0; i < N_CALL; i++) sink = ((uint64_t)TIMER_HI << 32) | TIMER_LO; c = cycles() - c0;
    B("call_timer64_raw_x100", c * 100 / N_CALL);
    c0 = cycles(); for (int i = 0; i < N_CALL; i++) sink = timer_now(); c = cycles() - c0;
    B("call_timer64_drv_x100", c * 100 / N_CALL);
    (void)sink;
    // UART: one byte into a FIFO with room (flush between groups of 16)
    uart_config(1000000, 0, 0);
    printf("@BAUDDIV %u\n", uart_bauddiv());
    c = 0;
    for (int g = 0; g < 4; g++) {
        uart_flush();
        c0 = cycles();
        for (int i = 0; i < 16; i++) { while (UART_STATUS & UART_ST_TXFULL) { } UART_TXDATA = 'a'; }
        c += cycles() - c0;
    }
    B("call_uart_byte_raw_x100", c * 100 / 64);
    c = 0;
    for (int g = 0; g < 4; g++) {
        uart_flush();
        c0 = cycles();
        for (int i = 0; i < 16; i++) uart_write_byte('b');
        c += cycles() - c0;
    }
    B("call_uart_byte_drv_x100", c * 100 / 64);
    uart_flush();
    // SPI byte at the fastest clock (CLKDIV 2): bus time dominates
    spi_config((SOC_CLK_HZ + 5) / 6, SPI_MODE0, 0);
    c0 = cycles();
    for (int i = 0; i < N_CALL; i++) { SPI_DATA = i; while (!(SPI_STATUS & 2u)) { } (void)SPI_DATA; }
    c = cycles() - c0;
    B("call_spi_byte_raw_x100", c * 100 / N_CALL);
    c0 = cycles(); for (int i = 0; i < N_CALL; i++) (void)spi_xfer_byte((uint8_t)i); c = cycles() - c0;
    B("call_spi_byte_drv_x100", c * 100 / N_CALL);
    // DMA: program and start one channel (4 bytes, SRAM -> scratchpad)
    static uint32_t one;
    c0 = cycles();
    for (int i = 0; i < 16; i++) {
        DMA_SRC(0) = (uint32_t)&one; DMA_DST(0) = SPM_BASE; DMA_COUNT(0) = 1;
        DMA_CTRL(0) = DMA_START | DMA_SSIZE(2) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC;
        while (DMA_STATUS(0) & DMA_ST_BUSY) { }
    }
    B("call_dma_1word_raw_x100", (cycles() - c0) * 100 / 16);
    c0 = cycles();
    for (int i = 0; i < 16; i++) {
        dma_start(0, &one, (void *)SPM_BASE, 1, DMA_SSIZE(2) | DMA_DSIZE(2) | DMA_SINC | DMA_DINC);
        dma_wait(0);
    }
    B("call_dma_1word_drv_x100", (cycles() - c0) * 100 / 16);
}

// ------------------------------------------------------------ 2. transfers
static uint8_t buf[4096] __attribute__((aligned(16)));
static uint8_t buf2[4096] __attribute__((aligned(16)));

static void bench_uart_tx(uint32_t baud, uint32_t n, const char *tag) {
    char name[48];
    uart_config(baud, 0, 0);
    printf("@BAUDDIV %u\n", uart_bauddiv());
    for (uint32_t i = 0; i < n; i++) buf[i] = (uint8_t)(i + 1);
    // polled
    uint32_t c0 = cycles();
    uart_write(buf, n);
    uart_flush();
    uint32_t c = cycles() - c0;
    snprintf_u(name, tag, "_tx_polled_cycles"); B(name, c);
    // interrupt: main does work while the ISR feeds the FIFO
    uart_config(baud, UART_TX_IRQ, 1);
    irq_global_enable();
    uart_stats.irqs = 0;
    uart_on_tx_complete(cb_done, 0);
    done_flag = 0; work = 0;
    c0 = cycles();
    uart_write(buf, n);              // ring is 256: n <= 256 queues at once
    uint32_t c_q = cycles() - c0;
    work_until_done();
    c = cycles() - c0;
    uart_on_tx_complete(0, 0);
    snprintf_u(name, tag, "_tx_irq_cycles"); B(name, c);
    snprintf_u(name, tag, "_tx_irq_queue_cycles"); B(name, c_q);
    snprintf_u(name, tag, "_tx_irq_free_permille"); B(name, free_pct_x10(work, c));
    snprintf_u(name, tag, "_tx_irq_irqs"); B(name, uart_stats.irqs);
    // DMA-fed
    uart_stats.irqs = 0;
    done_flag = 0; work = 0;
    c0 = cycles();
    uart_write_dma(buf, n, cb_done, 0);
    work_until_done();
    uart_flush();
    c = cycles() - c0;
    snprintf_u(name, tag, "_tx_dma_cycles"); B(name, c);
    snprintf_u(name, tag, "_tx_dma_free_permille"); B(name, free_pct_x10(work, c));
    snprintf_u(name, tag, "_tx_dma_irqs"); B(name, uart_stats.irqs);
    // interrupt, main asleep instead of working: how long is the core clocked?
    uart_config(baud, UART_TX_IRQ, 1);
    irq_global_enable();
    c0 = cycles();
    uint32_t m0 = timer_now32();
    uart_write(buf, n);
    PMU_WAIT_UNTIL(uart_tx_idle());
    c = cycles() - c0;
    uint32_t m = timer_now32() - m0;
    snprintf_u(name, tag, "_tx_irq_sleep_clocked_permille"); B(name, (uint64_t)c * 1000 / m);
    uart_config(baud, 0, 0);
}

// Counts loop iterations until n bytes are in the RX ring (or lim iterations).
static __attribute__((noinline)) void rx_wait(uint32_t n, uint32_t lim) {
    work = 0;
    while (uart_rx_available() < n && work < lim) work++;
}

static void __attribute__((unused)) bench_uart_rx(uint32_t baud, uint32_t n, const char *tag) {
    char name[48];
    // polled: the CPU does nothing but poll
    uart_config(baud, 0, 0);
    printf("@RX %u %u\n", n, uart_bauddiv());
    uint32_t got = 0, c0 = 0;
    while (got < n) {
        int ch = uart_read_byte();
        if (ch >= 0) { if (got == 0) c0 = cycles(); buf[got++] = (uint8_t)ch; }
    }
    uint32_t c = cycles() - c0;
    snprintf_u(name, tag, "_rx_polled_cycles"); B(name, c);
    // interrupt into the ring, main works
    uart_config(baud, UART_RX_IRQ, 1);
    irq_global_enable();
    // this wait loop calls uart_rx_available(), so it costs more per iteration
    // than work_until_done(): measure its own K first (nothing arrives yet)
    // (the same noinline function is used for the measurement, so the loop
    //  code, and therefore its cost per iteration, is identical)
    uint32_t k_rx = 0;
    for (int pass = 0; pass < 2; pass++) {         // pass 0 only warms the I-cache
        c0 = cycles();
        rx_wait(n, 5000);
        k_rx = (uint32_t)((uint64_t)(cycles() - c0) * 1000 / 5000);
    }
    snprintf_u(name, tag, "_rx_loop_cycles_x1000"); B(name, k_rx);
    uart_stats.irqs = 0;
    work = 0;
    printf("@RX %u %u\n", n, uart_bauddiv());
    while (!uart_rx_available()) { }
    c0 = cycles();
    rx_wait(n, 0xFFFFFFFFu);
    c = cycles() - c0;
    uint32_t ok = 1, k = (uint32_t)uart_read(buf, n);
    for (uint32_t i = 0; i < n; i++) ok &= buf[i] == (uint8_t)(i * 7);
    snprintf_u(name, tag, "_rx_irq_cycles"); B(name, c);
    snprintf_u(name, tag, "_rx_irq_free_permille"); B(name, (uint32_t)((uint64_t)work * k_rx / c));
    snprintf_u(name, tag, "_rx_irq_irqs"); B(name, uart_stats.irqs);
    snprintf_u(name, tag, "_rx_irq_ok"); B(name, ok && k == n);
    uart_config(baud, 0, 0);
}

#ifdef BOARD
#define SPI_EXPECT(i) (uint8_t)(i)      // MISO is wired to MOSI: we read back buf[]
#else
#define SPI_EXPECT(i) (uint8_t)(0xC3 ^ ((i) * 29))   // the bench's SPI slave
#endif
static void bench_spi(uint32_t hz, uint32_t n, const char *tag) {
    char name[48];
    uint32_t actual;
    spi_config(hz, SPI_MODE0, &actual);
    snprintf_u(name, tag, "_spi_hz"); B(name, actual);
    for (uint32_t i = 0; i < n; i++) buf[i] = (uint8_t)i;
    spi_select();
    uint32_t c0 = cycles();
    spi_xfer(buf, buf2, n);
    uint32_t c = cycles() - c0;
    spi_deselect();
    snprintf_u(name, tag, "_spi_polled_cycles"); B(name, c);
    irq_global_enable();
    done_flag = 0; work = 0;
    spi_select();
    c0 = cycles();
    spi_xfer_async(buf, buf2, n, cb_done, 0, 3);
    work_until_done();
    c = cycles() - c0;
    spi_deselect();
    snprintf_u(name, tag, "_spi_irq_cycles"); B(name, c);
    snprintf_u(name, tag, "_spi_irq_free_permille"); B(name, free_pct_x10(work, c));
    int ok = 1;
    for (uint32_t i = 0; i < n; i++) ok &= buf2[i] == SPI_EXPECT(i);
    snprintf_u(name, tag, "_spi_ok"); B(name, ok);
}

static void __attribute__((unused)) bench_i2c(uint32_t hz, uint32_t n, const char *tag) {
    char name[48];
    uint32_t actual;
    i2c_config(hz, &actual);
    snprintf_u(name, tag, "_i2c_hz"); B(name, actual);
    uint8_t ptr = 0;
    uint32_t c0 = cycles();
    drv_err_t e = i2c_write_read(0x50, &ptr, 1, buf, n);
    uint32_t c = cycles() - c0;
    snprintf_u(name, tag, "_i2c_polled_cycles"); B(name, c);
    irq_global_enable();
    static volatile drv_err_t res;
    done_flag = 0; work = 0;
    c0 = cycles();
    i2c_transfer_async(0x50, &ptr, 1, buf2, n, cb_done, 0, 3);
    work_until_done();
    c = cycles() - c0;
    snprintf_u(name, tag, "_i2c_irq_cycles"); B(name, c);
    snprintf_u(name, tag, "_i2c_irq_free_permille"); B(name, free_pct_x10(work, c));
    int ok = e == DRV_OK;
    for (uint32_t i = 0; i < n; i++) ok &= buf[i] == (uint8_t)(i * 7 + 3) && buf2[i] == buf[i];
    snprintf_u(name, tag, "_i2c_ok"); B(name, ok);
    (void)res;
}

static void bench_copy(uint32_t n) {
    char name[48];
    const char *tag = "copy4k";
    for (uint32_t i = 0; i < n; i++) buf[i] = (uint8_t)(i * 3);
    // lib.c memcpy (byte loop), cache warm
    memcpy(buf2, buf, n);
    uint32_t c0 = cycles();
    memcpy(buf2, buf, n);
    uint32_t c = cycles() - c0;
    snprintf_u(name, tag, "_cpu_bytes_cycles"); B(name, c);
    // word loop, unrolled by 4
    c0 = cycles();
    {
        const uint32_t *s = (const uint32_t *)buf;
        volatile uint32_t *d = (volatile uint32_t *)buf2;
        for (uint32_t i = 0; i < n / 4; i += 4) {
            uint32_t a = s[i], b2 = s[i + 1], cc = s[i + 2], dd = s[i + 3];
            d[i] = a; d[i + 1] = b2; d[i + 2] = cc; d[i + 3] = dd;
        }
    }
    c = cycles() - c0;
    snprintf_u(name, tag, "_cpu_words_cycles"); B(name, c);
    // DMA blocking (includes both cache flushes)
    for (uint32_t i = 0; i < n; i++) buf[i] = (uint8_t)(i * 5);   // dirty again
    c0 = cycles();
    dma_memcpy(buf2, buf, n);
    c = cycles() - c0;
    snprintf_u(name, tag, "_dma_cycles"); B(name, c);
    int ok = 1;
    for (uint32_t i = 0; i < n; i++) ok &= buf2[i] == (uint8_t)(i * 5);
    snprintf_u(name, tag, "_dma_ok"); B(name, ok);
    // DMA async, CPU works meanwhile
    for (uint32_t i = 0; i < n; i++) buf[i] = (uint8_t)(i * 9);
    irq_global_enable();
    done_flag = 0; work = 0;
    c0 = cycles();
    dma_memcpy_async(1, buf2, buf, n, cb_done, 0);
    work_until_done();
    c = cycles() - c0;
    snprintf_u(name, tag, "_dma_async_cycles"); B(name, c);
    snprintf_u(name, tag, "_dma_async_free_permille"); B(name, free_pct_x10(work, c));
    // scratchpad to scratchpad: no cache maintenance at all
    c0 = cycles();
    dma_memcpy((void *)(SPM_BASE + 4096), (void *)SPM_BASE, n);
    c = cycles() - c0;
    snprintf_u(name, tag, "_dma_spm_cycles"); B(name, c);
}

// ------------------------------------------------------------ 3. latency
// Each handler's first statement stamps mcycle. For the interrupt-attribute
// handler the compiler saves the registers it uses first, so that stamp also
// includes its prologue: it is "time to the first useful instruction".
static volatile uint32_t stamp;
static void h_plain(void) { stamp = cycles(); TIMER_MSIP = 0; }
static void __attribute__((interrupt("machine"))) h_vec(void) { stamp = cycles(); TIMER_MSIP = 0; }
static void h_timer(void) { stamp = TIMER_LO; TIMER_CMP_HI = 0xFFFFFFFFu; }

// CLINT mode: crt0's trap_entry saves 16 registers and calls this
static volatile uint32_t clint_mode;
void trap_handler(uint32_t mcause, uint32_t mepc) {
    (void)mepc;
    if (clint_mode && mcause == 0x80000003u) { stamp = cycles(); TIMER_MSIP = 0; return; }
    printf("unexpected trap %x\n", mcause);
    sim_exit(9);
}
extern void trap_entry(void);

static uint32_t __attribute__((noinline)) fire_msip(void) {
    uint32_t c0;
    stamp = 0;
    __asm__ volatile("csrr %0, mcycle\n\tsw %1, 0(%2)" : "=&r"(c0) : "r"(1), "r"(&TIMER_MSIP) : "memory");
    while (!stamp) { }
    return stamp - c0;
}

static void bench_latency(void) {
    uint32_t lat;
    // CLIC common entry (MSI = id 3, level-triggered, cleared in the handler)
    irq_attach(CLIC_ID_MSI, h_plain, 3, IRQ_LEVEL);
    irq_global_enable();
    fire_msip(); lat = fire_msip();                  // second run: warm caches
    B("lat_clic_common_cycles", lat);
    irq_attach_vectored(CLIC_ID_MSI, h_vec, 3, IRQ_LEVEL);
    fire_msip(); lat = fire_msip();
    B("lat_clic_vectored_cycles", lat);
    irq_detach(CLIC_ID_MSI);
    // CLINT mode, the v1/v2.1 way: direct mtvec, mie.MSIE
    irq_global_disable();
    clint_mode = 1;
    csr_write(mtvec, (uint32_t)trap_entry);
    csr_set(mie, 1u << 3);
    irq_global_enable();
    fire_msip(); lat = fire_msip();
    B("lat_clint_cycles", lat);
    irq_global_disable();
    csr_clear(mie, 1u << 3);
    clint_mode = 0;
    irq_init();                                      // back to CLIC mode
    // timer compare -> handler, mtime = cycles (PRESCALE 0)
    timer_init(0);
    irq_attach(CLIC_ID_MTI, h_timer, 3, IRQ_LEVEL);
    irq_global_enable();
    for (int k = 0; k < 2; k++) {
        stamp = 0;
        uint32_t t = TIMER_LO + 300;
        TIMER_CMP_HI = 0xFFFFFFFFu; TIMER_CMP_LO = t; TIMER_CMP_HI = TIMER_HI;
        while (!stamp) { }
        lat = stamp - t;
    }
    B("lat_timer_common_cycles", lat);
    irq_detach(CLIC_ID_MTI);
}

#ifdef BOARD
extern void (*console_redirect)(char);
static char cbuf[6144];
static uint32_t cn;
static void cbuf_putc(char c) { if (cn < sizeof cbuf) cbuf[cn++] = c; }
static void cbuf_dump(void) {
    console_redirect = 0;
    irq_global_disable();
    uart_config(115200, 0, 0);          // divisor 867: the boot ROM's console rate
    for (uint32_t i = 0; i < cn; i++) uart_write_byte((uint8_t)cbuf[i]);
    uart_flush();
}
#endif

int main(void) {
    irq_init();
    timer_init(0);
#ifdef BOARD
    console_redirect = cbuf_putc;
#endif
    printf("\n=== OnionSoC driver benchmarks (SOC_CLK_HZ %u) ===\n", SOC_CLK_HZ);
    calibrate();
    bench_calls();
    bench_latency();
    bench_copy(4096);
    bench_uart_tx(115200, 128, "uart115k");
    bench_uart_tx(1000000, 256, "uart1m");
#ifndef BOARD
    bench_uart_rx(1000000, 128, "uart1m");
#endif
    bench_spi((SOC_CLK_HZ + 5) / 6, 256, "spi16m");
    bench_spi(1000000, 64, "spi1m");
#ifndef BOARD
    bench_i2c(400000, 32, "i2c400k");
    bench_i2c(1000000, 32, "i2c1m");
#else
    printf("(board: UART RX and I2C benchmarks skipped: no bench sender, no EEPROM)\n");
    printf("\n");
    cbuf_dump();
#endif
    printf("BENCH DONE\n");
    return 0;
}
