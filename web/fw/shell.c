// shell.c — interactive UART shell + calculator
//
// UART RX interrupt -> INTC -> MEIP: received bytes go into a ring buffer in the
// handler; main() runs a line editor (echo, backspace) and a tiny command set.
//   <expression>    integer calculator: + - * / % ( ), decimal or 0x hex, e.g. (7+5)*0x10/3
//   led <hex>       set the 8 LEDs            hex <hex>   set the 7-segment digits
//   sw              read the switches and buttons
//   fib <n>         n-th Fibonacci number, with the cycles it took
//   primes <n>      count primes below n (sieve), with cycles and CPI
//   dot <n>         n-element Q15 dot product: accelerator vs software, cycles
//   info            core / clock / counters        help   this list
#include "board.h"

static volatile uint8_t rxb[64];
static volatile uint32_t rxh, rxt, rx_irqs;

void trap_handler(uint32_t mcause, uint32_t mepc) {
    if ((int32_t)mcause < 0 && (mcause & 0x1F) == 11) {
        uint32_t id = INTC_CLAIM;
        if (id == IRQ_SRC_UART) {
            int c;
            while ((c = uart_getc_nb()) >= 0) {             // drain the RX FIFO
                if (((rxh + 1) & 63) != rxt) { rxb[rxh] = (uint8_t)c; rxh = (rxh + 1) & 63; }
            }
            rx_irqs++;
        }
        return;
    }
    printf("\nunexpected trap mcause=%x mepc=%x\n", mcause, mepc);
    for (;;) { }
}
static int getc_blocking(void) {
    while (rxt == rxh) { }
    int c = rxb[rxt];
    rxt = (rxt + 1) & 63;
    return c;
}

// ------------------------------------------------------------ parsing helpers
static const char *p;
static int err;
static void skip(void) { while (*p == ' ') p++; }
static int32_t number(void) {
    skip();
    int32_t v = 0; int any = 0;
    if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X')) {
        p += 2;
        for (;; p++, any = 1) {
            int d = (*p >= '0' && *p <= '9') ? *p - '0' : (*p >= 'a' && *p <= 'f') ? *p - 'a' + 10
                  : (*p >= 'A' && *p <= 'F') ? *p - 'A' + 10 : -1;
            if (d < 0) break;
            v = v * 16 + d;
        }
    } else {
        while (*p >= '0' && *p <= '9') { v = v * 10 + (*p++ - '0'); any = 1; }
    }
    if (!any) err = 1;
    return v;
}
static uint32_t hexnum(void) {
    skip();
    uint32_t v = 0; int any = 0;
    if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X')) p += 2;
    for (;; p++, any = 1) {
        int d = (*p >= '0' && *p <= '9') ? *p - '0' : (*p >= 'a' && *p <= 'f') ? *p - 'a' + 10
              : (*p >= 'A' && *p <= 'F') ? *p - 'A' + 10 : -1;
        if (d < 0) break;
        v = v * 16 + d;
    }
    if (!any) err = 1;
    return v;
}
static int32_t expr(void);
static int32_t factor(void) {
    skip();
    if (*p == '(') { p++; int32_t v = expr(); skip(); if (*p == ')') p++; else err = 1; return v; }
    if (*p == '-') { p++; return -factor(); }
    return number();
}
static int32_t term(void) {
    int32_t v = factor();
    for (;;) {
        skip();
        char op = *p;
        if (op != '*' && op != '/' && op != '%') return v;
        p++;
        int32_t r = factor();
        if (op == '*') v *= r;                                  // MUL
        else if (r == 0) { err = 2; return 0; }
        else v = (op == '/') ? v / r : v % r;                   // DIV / REM
    }
}
static int32_t expr(void) {
    int32_t v = term();
    for (;;) {
        skip();
        if (*p == '+') { p++; v += term(); }
        else if (*p == '-') { p++; v -= term(); }
        else return v;
    }
}
static int word(const char *w) {
    const char *q = p;
    while (*w) if (*q++ != *w++) return 0;
    if (*q != ' ' && *q != 0) return 0;
    p = q;
    return 1;
}

// ------------------------------------------------------------ commands
static void timed_report(uint32_t cyc, uint32_t ins) {
    printf("  %u cycles, %u instructions, CPI %u.%02u, ", cyc, ins, cyc / ins, cyc * 100 / ins % 100);
    print_time(cyc);
    printf(" at %u MHz\n", F_CPU / 1000000u);
}
static void cmd_fib(uint32_t n) {
    uint32_t c0 = read_mcycle(), i0 = read_minstret();
    uint32_t a = 0, b = 1;
    for (uint32_t i = 0; i < n; i++) { uint32_t t = a + b; a = b; b = t; }
    uint32_t c = read_mcycle() - c0, ins = read_minstret() - i0;
    printf("fib(%u) = %u\n", n, a);
    timed_report(c, ins);
}
static uint8_t sieve[8192];
static void cmd_primes(uint32_t n) {
    if (n > 8192) n = 8192;
    uint32_t c0 = read_mcycle(), i0 = read_minstret();
    uint32_t cnt = 0;
    for (uint32_t i = 0; i < n; i++) sieve[i] = 1;
    for (uint32_t i = 2; i < n; i++) {
        if (!sieve[i]) continue;
        cnt++;
        for (uint32_t j = i * i; j < n; j += i) sieve[j] = 0;
    }
    uint32_t c = read_mcycle() - c0, ins = read_minstret() - i0;
    printf("%u primes below %u\n", cnt, n);
    timed_report(c, ins);
}
static void cmd_dot(uint32_t n) {
    if (n < 1) n = 1;
    if (n > 256) n = 256;
    static int16_t x[256], w[256];
    for (uint32_t i = 0; i < n; i++) { x[i] = (int16_t)(i * 251 - 9000); w[i] = (int16_t)(12000 - i * 97); }
    uint32_t c0 = read_mcycle();
    int64_t acc = 0;
    for (uint32_t i = 0; i < n; i++) acc += (int32_t)x[i] * w[i];
    int32_t sw = (int32_t)((acc + (1 << 14)) >> 15);
    uint32_t c_sw = read_mcycle() - c0;
    c0 = read_mcycle();
    for (uint32_t i = 0; i < n; i++) { ACC_XBUF(i) = (uint16_t)x[i]; ACC_WBUF(i) = (uint16_t)w[i]; }
    ACC_LEN = n; ACC_SHIFT = 15; ACC_CTRL = ACC_CTRL_START;
    while (!(ACC_STATUS & ACC_ST_DONE)) { }
    int32_t hw = (int32_t)ACC_RESULT;
    uint32_t c_hw = read_mcycle() - c0, eng = ACC_CYCLES;
    ACC_STATUS = ACC_ST_DONE;
    printf("dot(%u) software %d in %u cycles | accelerator %d in %u cycles (engine %u) | %s\n",
           n, sw, c_sw, hw, c_hw, eng, sw == hw ? "bit-exact" : "MISMATCH");
}
static void cmd_info(void) {
    uint32_t misa; __asm__ volatile("csrr %0, misa" : "=r"(misa));
#if ONION_VER == 1
    printf("OnionSoC v1: RV32IM 5-stage, misa=%08x, board clock %u MHz\n", misa, F_CPU / 1000000u);
#else
    printf("OnionSoC v2: RV32IM Zba Zbb 5-stage, misa=%08x, board clock %u MHz\n", misa, F_CPU / 1000000u);
#endif
    printf("mcycle=%u minstret=%u, UART RX interrupts so far: %u\n", read_mcycle(), read_minstret(), rx_irqs);
    printf("chip time since reset: "); print_time(mtime_lo()); printf("\n");
}
static void help(void) {
    printf("commands:\n"
           "  <expr>        calculator, e.g. (7+5)*0x10/3   (uses the MUL/DIV unit)\n"
           "  led <hex>     set LEDs          hex <hex>   set 7-seg display\n"
           "  sw            read switches     info        core and counters\n"
           "  fib <n>       Fibonacci         primes <n>  sieve, with CPI\n"
           "  dot <n>       accelerator vs software dot product (n <= 256)\n");
}

int main(void) {
    uart_init(BAUDDIV);
    GPIO_OE = LED_MASK | HEX_MASK;
    UART_CTRL = 0x7;                          // tx_en | rx_en | rx_irq_en
    INTC_ENABLE = 1u << IRQ_SRC_UART;
    csr_set_mie(MIE_MEIE);
    irq_on();
    printf("\n== OnionSoC shell ==  type 'help'.\n");
    char line[80];
    for (;;) {
        printf("onion> ");
        uint32_t n = 0;
        for (;;) {
            int c = getc_blocking();
            if (c == '\r' || c == '\n') { printf("\n"); break; }
            if ((c == 8 || c == 127)) { if (n) { n--; printf("\b \b"); } continue; }
            if (c >= 32 && c < 127 && n < sizeof line - 1) { line[n++] = (char)c; uart_putc((char)c); }
        }
        line[n] = 0;
        p = line; err = 0;
        skip();
        if (!*p) continue;
        if (word("help")) help();
        else if (word("info")) cmd_info();
        else if (word("led")) { uint32_t v = hexnum(); if (!err) { leds(v); printf("LEDs = %02x\n", v & 0xFF); } }
        else if (word("hex")) { uint32_t v = hexnum(); if (!err) { hex2(v); printf("display = %02x\n", v & 0xFF); } }
        else if (word("sw")) { uint32_t in = gpio_in(); printf("SW=%02x BTN0=%u BTN1=%u\n", SW(in), !!(in & BTN0), !!(in & BTN1)); }
        else if (word("fib")) { int32_t v = number(); if (!err) cmd_fib((uint32_t)v); }
        else if (word("primes")) { int32_t v = number(); if (!err) cmd_primes((uint32_t)v); }
        else if (word("dot")) { int32_t v = number(); if (!err) cmd_dot((uint32_t)v); }
        else {
            int32_t v = expr();
            skip();
            if (err == 2) printf("division by zero\n");
            else if (err || *p) printf("? unknown command or bad expression (try 'help')\n");
            else printf("= %d  (0x%08x)\n", v, (uint32_t)v);
            err = 0;
        }
        if (err && err != 2) printf("? expected a number\n");
    }
}
