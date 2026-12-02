# vec.S — CLIC-mode trap entry and helpers for the CLIC system test (OnionSoC v2.2)
#
# In CLIC mode (mtvec[1:0] = 3) the hart goes to the 64-byte-aligned mtvec base
# for every exception and for every interrupt that is not hardware vectored.
# clic_base is that common entry: it saves the caller-saved registers, sends
# exceptions to the C exc_handler, and serves interrupts with the CLIC's
# standard mnxti loop: each `csrrci a0, mnxti, 8` claims the best pending
# non-vectored interrupt above the interrupted context's level and returns a
# pointer to its table entry (or 0), so back-to-back interrupts are served
# without a second trap entry or exit ("tail chaining").
#
# tp is used as a cycle stamp: the first instruction of clic_base and of
# lat_isr records mcycle in it, so the test can measure trap latency. The C
# code never uses tp (no thread-local storage).

    .section .text
    .align 6
    .globl clic_base
clic_base:
    csrr tp, mcycle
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
    bltz a0, 2f
    # exception: a0 = mcause, a1 = mepc; the handler returns the new mepc
    csrr a1, mepc
    call exc_handler
    csrw mepc, a0
    j    9f
2:  # interrupt: count trap entries, then the mnxti service loop
    la   t0, irq_entries
    lw   t1, 0(t0)
    addi t1, t1, 1
    sw   t1, 0(t0)
3:  csrrci a0, 0x345, 8         # claim next (MIE stays 0: not preemptible)
    beqz a0, 9f
    lw   a0, 0(a0)              # table entry: handler address
    jalr a0
    j    3b
9:  lw   ra,  0(sp)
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

# Hardware-vectored latency probe: stamp and return. Touches only tp.
    .align 2
    .globl lat_isr
lat_isr:
    csrr tp, mcycle
    mret

# uint32_t trigger(volatile uint8_t *ip): pend an edge interrupt by software and
# return the mcycle value read just before the store. Interrupts must be on;
# the handler runs inside the nops and leaves its stamp in tp.
    .globl trigger
trigger:
    li   t1, 1
    csrr t0, mcycle
    sb   t1, 0(a0)
    nop
    nop
    nop
    nop
    nop
    nop
    nop
    nop
    nop
    nop
    nop
    nop
    nop
    nop
    nop
    nop
    mv   a0, t0
    ret

    .globl read_tp
read_tp:
    mv   a0, tp
    ret

# int vf_fault_test(volatile uint8_t *ip): pend a hardware-vectored interrupt
# whose table entry cannot be fetched. The table fetch faults, which loses the
# interrupted context (mepc = table address), so exc_handler resumes at
# vf_recover. Nothing here relies on registers other than sp and ra, which the
# trap entry preserves.
    .globl vf_fault_test
    .globl vf_recover
vf_fault_test:
    li   t1, 1
    csrsi mstatus, 8
    sb   t1, 0(a0)
1:  j    1b
vf_recover:
    csrci mstatus, 8
    li   a0, 1
    ret

# uint32_t mret_vec_test(void): MRET with mcause.minhv = 1 treats mepc as the
# address of a table entry and jumps to the handler it points to.
    .globl mret_vec_test
mret_vec_test:
    la   t0, mret_tab
    csrw mepc, t0
    li   t0, 0x70000000         # minhv = 1, mpp = M, mpie = 0, mpil = 0
    csrw mcause, t0
    mret
mret_target:
    li   a0, 0x5A
    ret

    .section .rodata
    .align 2
mret_tab:
    .word mret_target
