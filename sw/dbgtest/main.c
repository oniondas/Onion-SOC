// main.c — target program for the JTAG debug tests (scripts/debug_test.py)
// Runs forever. The debugger halts it, inspects/changes registers and memory,
// single-steps the pure-ALU loop `step_loop` (compared against the ISS), plants
// a software breakpoint, redirects dpc to `marker`, and resets it (ndmreset).
//   s2 = 0x12345678, s3 = 0xCAFEF00D   constants to read back
//   s4                                  copied to `mirror` every iteration
//   counter                             incremented every iteration, also
//                                       written to GPIO_OUT (uncached: visible
//                                       to System Bus Access while running)
#include <stdint.h>
#include "soc.h"
#include "lib.h"

volatile uint32_t counter, mirror, marker_hit, boots;

void marker(void) {
    marker_hit = 0x600DF00Du;
    for (;;) counter++;
}

int main(void) {
    uart_init(UART_DIV);
    boots++;
    printf("dbgtest running (boot %u)\n", boots);
    __asm__ volatile(
        "  li   s2, 0x12345678\n"
        "  li   s3, 0xCAFEF00D\n"
        "  li   s4, 0\n"
        "  li   t0, 0\n"
        "  li   t1, 0\n"
        "  li   s5, 0\n"
        "  li   t3, 1000\n"
        "1: lw   t4, 0(%[cnt])\n"
        "  addi t4, t4, 1\n"
        "  sw   t4, 0(%[cnt])\n"
        "  sw   t4, 0(%[gpio])\n"
        "  sw   s4, 0(%[mir])\n"
        "  .globl step_loop\n"
        "step_loop:\n"
        "  addi t0, t0, 1\n"
        "  xor  t1, t1, t0\n"
        "  slli t2, t0, 3\n"
        "  add  s5, s5, t2\n"
        "  sh2add s6, t0, t1\n"
        "  bne  t0, t3, 2f\n"
        "  li   t0, 0\n"
        "2: j    1b\n"
        :: [cnt] "r"(&counter), [mir] "r"(&mirror), [gpio] "r"(&GPIO_OUT)
        : "t0", "t1", "t2", "t3", "t4", "s2", "s3", "s4", "s5", "s6", "memory");
    return 0;
}
