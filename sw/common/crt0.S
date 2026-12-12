# crt0.S — OnionSoC firmware start-up (runs from SRAM, entered from the boot ROM)
#   1. stack pointer = top of SRAM, global pointer for small-data access
#   2. zero .bss   3. install the trap vector   4. call main, report exit code
    .section .text.init
    .globl _start
_start:
    .option push
    .option norelax
    la   gp, __global_pointer$
    .option pop
    la   sp, __stack_top
    la   t0, __bss_start
    la   t1, __bss_end
1:  bgeu t0, t1, 2f
    sw   zero, 0(t0)
    addi t0, t0, 4
    j    1b
2:  la   t0, trap_entry
    csrw mtvec, t0
    call main
    # drain the UART (TX FIFO empty and shifter idle) before reporting exit
    li   t0, 0x20000000
4:  lw   t1, 8(t0)
    andi t2, t1, 0x22
    li   t3, 0x02
    bne  t2, t3, 4b
    # exit code: main's return value through the sim-control EXIT register
    slli a0, a0, 1
    ori  a0, a0, 1
    li   t0, 0x2000F000
    sw   a0, 0(t0)
3:  wfi
    j    3b

# Generic trap entry: save caller-saved registers, call C handler
#   void trap_handler(uint32_t mcause, uint32_t mepc)
    .align 2
    .weak trap_handler
    .globl trap_entry
trap_entry:
    addi sp, sp, -64
    sw   ra,  0(sp)
    sw   t0,  4(sp)
    sw   t1,  8(sp)
    sw   t2, 12(sp)
    sw   a0, 16(sp)
    sw   a1, 20(sp)
    sw   a2, 24(sp)
    sw   a3, 28(sp)
    sw   a4, 32(sp)
    sw   a5, 36(sp)
    sw   a6, 40(sp)
    sw   a7, 44(sp)
    sw   t3, 48(sp)
    sw   t4, 52(sp)
    sw   t5, 56(sp)
    sw   t6, 60(sp)
    csrr a0, mcause
    csrr a1, mepc
    call trap_handler
    lw   ra,  0(sp)
    lw   t0,  4(sp)
    lw   t1,  8(sp)
    lw   t2, 12(sp)
    lw   a0, 16(sp)
    lw   a1, 20(sp)
    lw   a2, 24(sp)
    lw   a3, 28(sp)
    lw   a4, 32(sp)
    lw   a5, 36(sp)
    lw   a6, 40(sp)
    lw   a7, 44(sp)
    lw   t3, 48(sp)
    lw   t4, 52(sp)
    lw   t5, 56(sp)
    lw   t6, 60(sp)
    addi sp, sp, 64
    mret
