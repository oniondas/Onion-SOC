# irq_entry.S — CLIC common entry: exceptions and non-vectored interrupts
#
# In CLIC mode (mtvec[1:0] = 3) the hart jumps to (mtvec & ~63) for every
# exception and for every interrupt whose shv bit is 0.
#
# Interrupt path (the preemptible mnxti loop from the CLIC draft):
#   1. save the caller-saved registers (the C handlers save the rest themselves)
#      and mepc/mcause, which a nested interrupt would overwrite
#   2. csrrsi a0, mnxti, MIE
#        claims the best pending non-vectored interrupt above the interrupted
#        context's level, returns &irq_vector_table[id] (or 0), and sets MIE,
#        so a HIGHER level can now preempt the handler. An equal or lower level
#        cannot: the hardware only takes level > mintstatus.mil.
#   3. call the handler, go back to 2; mnxti returns 0 when nothing is left
#   4. MIE off, restore mepc/mcause, restore registers, mret
#   Step 3 -> 2 is "tail chaining": back-to-back interrupts cost one loop
#   iteration (about 6 instructions), not a full restore + mret + new entry.
#
# Frame (80 bytes, keeps sp 16-byte aligned as the ABI requires):
#   0 ra | 4..28 t0-t6 | 32..60 a0-a7 | 64 mepc | 68 mcause
    .section .text
    .align 6
    .globl irq_common_entry
irq_common_entry:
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

    la   t0, irq_entry_count
    lw   t1, 0(t0)
    addi t1, t1, 1
    sw   t1, 0(t0)
.Lclaim:
    csrrsi a0, 0x345, 8           # mnxti: claim next, enable preemption
    beqz a0, .Ldone
    lw   a0, 0(a0)                # handler address from the table slot
    jalr a0
    j    .Lclaim

.Lexception:
    call exc_handler              # a0 = mcause, a1 = mepc -> a0 = resume pc
    sw   a0, 64(sp)

.Ldone:
    csrci mstatus, 8              # no preemption while mepc/mcause are restored
    lw   a1, 64(sp)
    lw   a0, 68(sp)
    csrw mepc, a1
    csrw mcause, a0               # restores mpil/mpie/mpp for the mret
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
    mret
