# portasm.S — FreeRTOS port for OnionSoC v2.2: the three assembly routines
#
#   freertos_common_entry   exceptions + kernel-aware (non-vectored) interrupts
#   freertos_yield_isr      the context switch (CLIC ID 31, level 1, vectored)
#   xPortStartFirstTask     pops the first task's frame and MRETs into it
#
# Task frame (128 bytes, on the task's own stack; port.c builds the first one):
#   0 mepc | 4 mcause | 8 ra | 12..20 t0-t2 | 24..28 s0-s1 | 32..60 a0-a7 |
#   64..103 s2-s11 | 104..116 t3-t6 | 120..127 pad
# gp and tp are never saved: every task shares them.

#define KERNEL_THRESH ((4 << 5) | 0x1F)     /* configKERNEL_MAX_LEVEL = 4 */
#define CSR_MNXTI       0x345
#define CSR_MINTTHRESH  0x347
#define CSR_MSCRATCHCSWL 0x349

    .section .text

# ----------------------------------------------------------------------------
# Common entry. Same structure as the driver layer's irq_entry.S (save the
# caller-saved registers, then claim interrupts with mnxti until none is left),
# with one addition: the first and last instructions swap sp with mscratch
# through mscratchcswl. That CSR swaps only when the trap moved the hart between
# level 0 and a non-zero level, i.e. exactly when an interrupt lands on a task.
# Then sp becomes the interrupt stack. A nested interrupt (level a -> b, both
# non-zero) or an exception (level unchanged) does not swap and keeps using
# whatever stack it found. Result: task stacks never hold interrupt frames, and
# the interrupt stack is sized once for the deepest nesting.
    .align 6
    .globl freertos_common_entry
freertos_common_entry:
    csrrw sp, CSR_MSCRATCHCSWL, sp
    addi sp, sp, -80
    sw   ra,  0(sp)
    sw   t0,  4(sp)
    sw   t1,  8(sp)
    sw   t2, 12(sp)
    sw   t3, 16(sp)
    sw   t4, 20(sp)
    sw   t5, 24(sp)
    sw   t6, 28(sp)
    sw   a0, 32(sp)
    sw   a1, 36(sp)
    sw   a2, 40(sp)
    sw   a3, 44(sp)
    sw   a4, 48(sp)
    sw   a5, 52(sp)
    sw   a6, 56(sp)
    sw   a7, 60(sp)
    csrr a1, mepc
    csrr a0, mcause
    sw   a1, 64(sp)
    sw   a0, 68(sp)
    bgez a0, .Lexception          # mcause[31] = 0: synchronous exception
.Lclaim:
    csrrsi a0, CSR_MNXTI, 8       # claim the best pending interrupt, MIE on
    beqz a0, .Ldone
    lw   a0, 0(a0)
    jalr a0
    j    .Lclaim

.Lexception:
    call exc_handler              # a0 = mcause, a1 = mepc -> a0 = resume pc
    sw   a0, 64(sp)

.Ldone:
    csrci mstatus, 8
    lw   a1, 64(sp)
    lw   a0, 68(sp)
    csrw mepc, a1
    csrw mcause, a0
    lw   ra,  0(sp)
    lw   t0,  4(sp)
    lw   t1,  8(sp)
    lw   t2, 12(sp)
    lw   t3, 16(sp)
    lw   t4, 20(sp)
    lw   t5, 24(sp)
    lw   t6, 28(sp)
    lw   a0, 32(sp)
    lw   a1, 36(sp)
    lw   a2, 40(sp)
    lw   a3, 44(sp)
    lw   a4, 48(sp)
    lw   a5, 52(sp)
    lw   a6, 56(sp)
    lw   a7, 60(sp)
    addi sp, sp, 80
    csrrw sp, CSR_MSCRATCHCSWL, sp   # back to the task's stack (if we swapped)
    mret

# ----------------------------------------------------------------------------
# Context switch. Hardware vectored at level 1, the lowest level, so it is only
# ever taken from a task (level 0) with no other interrupt active: sp is the
# interrupted task's stack and the frame we push describes that task alone.
    .align 2
    .globl freertos_yield_isr
freertos_yield_isr:
    addi sp, sp, -128
    sw   x1,   8(sp)
    sw   x5,  12(sp)
    sw   x6,  16(sp)
    sw   x7,  20(sp)
    sw   x8,  24(sp)
    sw   x9,  28(sp)
    sw   x10, 32(sp)
    sw   x11, 36(sp)
    sw   x12, 40(sp)
    sw   x13, 44(sp)
    sw   x14, 48(sp)
    sw   x15, 52(sp)
    sw   x16, 56(sp)
    sw   x17, 60(sp)
    sw   x18, 64(sp)
    sw   x19, 68(sp)
    sw   x20, 72(sp)
    sw   x21, 76(sp)
    sw   x22, 80(sp)
    sw   x23, 84(sp)
    sw   x24, 88(sp)
    sw   x25, 92(sp)
    sw   x26, 96(sp)
    sw   x27, 100(sp)
    sw   x28, 104(sp)
    sw   x29, 108(sp)
    sw   x30, 112(sp)
    sw   x31, 116(sp)
    csrr t0, mepc
    csrr t1, mcause
    sw   t0, 0(sp)
    sw   t1, 4(sp)
    lw   t0, pxCurrentTCB         # pxCurrentTCB->pxTopOfStack = sp
    sw   sp, 0(t0)

    # Pick the next task, still on the old task's stack (its top lines are in the
    # D-cache: we just wrote them; the interrupt stack's may not be), with the
    # threshold at the kernel's top level and MIE on, so interrupts above
    # KERNEL_MAX are not delayed by the switch at all.
    li   t0, KERNEL_THRESH
    csrw CSR_MINTTHRESH, t0
    csrsi mstatus, 8
    call vTaskSwitchContext
    csrci mstatus, 8
    csrw CSR_MINTTHRESH, zero
    lw   t0, pxCurrentTCB
    lw   sp, 0(t0)
    j    .Lrestore

# ----------------------------------------------------------------------------
# Start the first task: interrupts off, threshold back to 0, pop its frame.
    .globl xPortStartFirstTask
xPortStartFirstTask:
    csrci mstatus, 8
    csrw CSR_MINTTHRESH, zero
    lw   t0, pxCurrentTCB
    lw   sp, 0(t0)
.Lrestore:
    lw   t0, 0(sp)
    lw   t1, 4(sp)
    csrw mepc, t0
    csrw mcause, t1               # mpil = 0, mpie = 1, mpp = M for the MRET
    lw   x1,   8(sp)
    lw   x5,  12(sp)
    lw   x6,  16(sp)
    lw   x7,  20(sp)
    lw   x8,  24(sp)
    lw   x9,  28(sp)
    lw   x10, 32(sp)
    lw   x11, 36(sp)
    lw   x12, 40(sp)
    lw   x13, 44(sp)
    lw   x14, 48(sp)
    lw   x15, 52(sp)
    lw   x16, 56(sp)
    lw   x17, 60(sp)
    lw   x18, 64(sp)
    lw   x19, 68(sp)
    lw   x20, 72(sp)
    lw   x21, 76(sp)
    lw   x22, 80(sp)
    lw   x23, 84(sp)
    lw   x24, 88(sp)
    lw   x25, 92(sp)
    lw   x26, 96(sp)
    lw   x27, 100(sp)
    lw   x28, 104(sp)
    lw   x29, 108(sp)
    lw   x30, 112(sp)
    lw   x31, 116(sp)
    addi sp, sp, 128
    mret
