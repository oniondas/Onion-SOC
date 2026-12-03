// OnionSoC test environment "p" (v2.2): the same behaviour as the upstream
// riscv-tests env/p, written for this SoC. Unlike env/ (machine mode only), it
//   * grants all memory with one PMP entry (pmpaddr0 = all ones, NAPOT, RWX),
//   * sets mstatus = 0 and enters the test with MRET, so rv32u* tests run in
//     U-mode (MPP = U) and rv32mi tests switch to M with RVTEST_RV32M,
//   * reports pass/fail with ECALL; the trap handler accepts ECALL from U or M
//     and otherwise jumps to the test's own mtvec_handler if it defines one.
// Pass/fail goes to the sim-control EXIT register (memory_map.md §2.7):
// TESTNUM = 1 → exit 0 (pass), (n << 1) | 1 → exit n.
#ifndef ONION_RISCV_TEST_P_H
#define ONION_RISCV_TEST_P_H

#include "encoding.h"

#define SIMCTRL_EXIT 0x2000F000

#define RVTEST_RV32U .macro init; .endm
#define RVTEST_RV64U RVTEST_RV32U
#define RVTEST_RV32M .macro init; li a0, MSTATUS_MPP; csrs mstatus, a0; .endm
#define RVTEST_RV64M RVTEST_RV32M

#define TESTNUM gp

#define CHECK_XLEN
#define EXTRA_TVEC_USER
#define EXTRA_TVEC_MACHINE
#define EXTRA_INIT
#define EXTRA_INIT_TIMER
#define INTERRUPT_HANDLER j other_exception

#define RVTEST_CODE_BEGIN                                               \
        .section .text.init;                                            \
        .align  6;                                                      \
        .weak mtvec_handler;                                            \
        .globl _start;                                                  \
_start:                                                                 \
        j reset_vector;                                                 \
        .align 2;                                                       \
trap_vector:                                                            \
        csrr t5, mcause;                                                \
        li t6, CAUSE_USER_ECALL;                                        \
        beq t5, t6, write_tohost;                                       \
        li t6, CAUSE_MACHINE_ECALL;                                     \
        beq t5, t6, write_tohost;                                       \
        la t5, mtvec_handler;                                           \
        beqz t5, 95f;                                                   \
        jr t5;                                                          \
95:     csrr t5, mcause;                                                \
        bgez t5, handle_exception;                                      \
        INTERRUPT_HANDLER;                                              \
handle_exception:                                                       \
other_exception:                                                        \
        ori TESTNUM, TESTNUM, 1337;                                     \
write_tohost:                                                           \
        li t5, SIMCTRL_EXIT;                                            \
        sw TESTNUM, 0(t5);                                              \
96:     j 96b;                                                          \
reset_vector:                                                           \
        la t0, 97f;                                                     \
        csrw mtvec, t0;                                                 \
        li t0, -1;                                                      \
        csrw pmpaddr0, t0;                                              \
        li t0, PMP_NAPOT | PMP_R | PMP_W | PMP_X;                       \
        csrw pmpcfg0, t0;                                               \
        .align 2;                                                       \
97:     csrwi mie, 0;                                                   \
        li TESTNUM, 0;                                                  \
        la t0, trap_vector;                                             \
        csrw mtvec, t0;                                                 \
        csrwi mstatus, 0;                                               \
        init;                                                           \
        EXTRA_INIT;                                                     \
        EXTRA_INIT_TIMER;                                               \
        la t0, 98f;                                                     \
        csrw mepc, t0;                                                  \
        csrr a0, mhartid;                                               \
        mret;                                                           \
98:

#define RVTEST_CODE_END                                                 \
        unimp

#define RVTEST_PASS                                                     \
        fence;                                                          \
        li TESTNUM, 1;                                                  \
        li a7, 93;                                                      \
        li a0, 0;                                                       \
        ecall

#define RVTEST_FAIL                                                     \
        fence;                                                          \
99:     beqz TESTNUM, 99b;                                              \
        sll TESTNUM, TESTNUM, 1;                                        \
        or TESTNUM, TESTNUM, 1;                                         \
        li a7, 93;                                                      \
        addi a0, TESTNUM, 0;                                            \
        ecall

#define EXTRA_DATA

#define RVTEST_DATA_BEGIN                                               \
        EXTRA_DATA                                                      \
        .align 4; .global begin_signature; begin_signature:

#define RVTEST_DATA_END .align 4; .global end_signature; end_signature:

#endif
