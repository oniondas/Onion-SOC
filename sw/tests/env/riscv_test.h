// OnionSoC test environment for the riscv-tests ISA suite (written for this SoC).
// The standard test bodies (isa/rv64ui/*.S + test_macros.h) are used unmodified;
// only this environment header is ours. Machine mode only, bare metal, no VM.
// Local labels use 9x numbers so they never capture the tests' own 1f/2f.
// Pass/fail is reported through the sim-control EXIT register (memory_map.md §2.7).
#ifndef ONION_RISCV_TEST_H
#define ONION_RISCV_TEST_H

#define SIMCTRL_EXIT 0x2000F000

#define RVTEST_RV32U .macro init; .endm
#define RVTEST_RV64U RVTEST_RV32U
#define RVTEST_RV32M .macro init; .endm
#define RVTEST_RV64M RVTEST_RV32M

#define TESTNUM gp

#define RVTEST_CODE_BEGIN                                               \
        .section .text.init;                                            \
        .align  6;                                                      \
        .globl _start;                                                  \
_start:                                                                 \
        la t0, trap_vector;                                             \
        csrw mtvec, t0;                                                 \
        li TESTNUM, 0;                                                  \
        init;                                                           \
        j test_body;                                                    \
        .align 2;                                                       \
trap_vector:                                                            \
        /* any unexpected trap = failure with code 1337 */              \
        li t5, SIMCTRL_EXIT;                                            \
        li t6, (1337 << 1) | 1;                                         \
        sw t6, 0(t5);                                                   \
91:     j 91b;                                                          \
test_body:

#define RVTEST_CODE_END                                                 \
        unimp

#define RVTEST_PASS                                                     \
        fence;                                                          \
        li TESTNUM, 1;                                                  \
        li t5, SIMCTRL_EXIT;                                            \
        sw TESTNUM, 0(t5);                                              \
92:     j 92b;

#define RVTEST_FAIL                                                     \
        fence;                                                          \
93:     beqz TESTNUM, 93b;                                               \
        sll TESTNUM, TESTNUM, 1;                                        \
        or TESTNUM, TESTNUM, 1;                                         \
        li t5, SIMCTRL_EXIT;                                            \
        sw TESTNUM, 0(t5);                                              \
94:     j 94b;

#define EXTRA_DATA

#define RVTEST_DATA_BEGIN                                               \
        EXTRA_DATA                                                      \
        .align 4; .global begin_signature; begin_signature:

#define RVTEST_DATA_END .align 4; .global end_signature; end_signature:

#endif
