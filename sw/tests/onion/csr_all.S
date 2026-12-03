# csr_all.S — OnionSoC directed test: every implemented CSR, WARL masks,
# read-only/unknown CSR traps, ECALL/EBREAK causes, MRET, simctrl PUTC.
# Self-checking (gp = test number, EXIT code = failing test) and, like the
# riscv-tests, trace-compared instruction by instruction against model/iss.py.
# Timing-dependent counters (cycle, time, low instret) are read into x0 so the
# trace stays deterministic while the RTL read path is still exercised.

    .equ SIM, 0x2000F000

    .macro CHECK reg, val
    li   t6, \val
    bne  \reg, t6, fail
    .endm
    .macro NEXT
    addi gp, gp, 1
    .endm

    .section .text.init
    .globl _start
_start:
    la   t0, trap
    csrw mtvec, t0
    li   gp, 1
    li   s0, 0                  # trap counter

    # 1 identification CSRs
    csrr t0, misa
    CHECK t0, 0x40101100
    NEXT
    csrr t0, mvendorid
    CHECK t0, 0
    csrr t0, marchid
    CHECK t0, 0
    csrr t0, mhartid
    CHECK t0, 0
    csrr t0, mimpid
    CHECK t0, 1
    NEXT                        # 3 mscratch: RW / RS / RC and immediate forms
    li   t1, 0xdeadbeef
    csrrw t0, mscratch, t1
    csrr t0, mscratch
    CHECK t0, 0xdeadbeef
    li   t1, 0x00000110
    csrrs t0, mscratch, t1
    CHECK t0, 0xdeadbeef
    csrr t0, mscratch
    CHECK t0, 0xdeadbfff
    li   t1, 0xffff0000
    csrrc t0, mscratch, t1
    csrr t0, mscratch
    CHECK t0, 0x0000bfff
    csrrwi t0, mscratch, 5
    csrrsi t0, mscratch, 0x18
    csrrci t0, mscratch, 1
    csrr t0, mscratch
    CHECK t0, 0x1c
    csrrs t0, mscratch, x0      # read without write
    CHECK t0, 0x1c
    NEXT                        # 4 mepc is 4-byte aligned (WARL)
    li   t1, 0x12345677
    csrw mepc, t1
    csrr t0, mepc
    CHECK t0, 0x12345674
    NEXT                        # 5 mcause / mtval are plain R/W
    li   t1, 0x8000000b
    csrw mcause, t1
    csrr t0, mcause
    CHECK t0, 0x8000000b
    li   t1, 0xcafef00d
    csrw mtval, t1
    csrr t0, mtval
    CHECK t0, 0xcafef00d
    NEXT                        # 6 mie keeps only MSIE/MTIE/MEIE
    li   t1, -1
    csrw mie, t1
    csrr t0, mie
    CHECK t0, 0x888
    csrw mie, x0
    NEXT                        # 7 mip: nothing pending, writes ignored
    csrr t0, mip
    CHECK t0, 0
    csrw mip, t1
    csrr t0, mip
    CHECK t0, 0
    csrw misa, x0               # WARL, ignored
    csrr t0, misa
    CHECK t0, 0x40101100
    NEXT                        # 8 mstatus: MIE/MPIE writable; v2.2: MPP is WARL {U, M}, MPRV, TW
    csrw mstatus, t1            # mie = 0, so enabling MIE cannot trap
    csrr t0, mstatus
    CHECK t0, 0x221888          # TW, MPRV, MPP = M, MPIE, MIE
    csrw mstatus, x0
    csrr t0, mstatus
    CHECK t0, 0                 # MPP = U
    li   t2, 0x1000             # MPP = 01 (S, not implemented) reads back as U
    csrw mstatus, t2
    csrr t0, mstatus
    CHECK t0, 0
    li   t2, 0x1800
    csrw mstatus, t2
    NEXT                        # 9 mtvec: bit 1 reserved, bit 0 = vectored
    csrr s1, mtvec
    li   t1, -1
    csrw mtvec, t1
    csrr t0, mtvec
    CHECK t0, 0xffffffc3        # v2.2: mode 11 = CLIC mode, base 64-byte aligned
    li   t1, -2
    csrw mtvec, t1              # mode 10 (reserved) -> 00
    csrr t0, mtvec
    CHECK t0, 0xfffffffc
    li   t1, 0x10000041
    csrw mtvec, t1
    csrr t0, mtvec
    CHECK t0, 0x10000041
    csrw mtvec, s1
    NEXT                        # 10 64-bit counters: write and read high halves
    csrw mcycle, x0
    li   t1, 5
    csrw mcycleh, t1
    csrr t0, mcycleh
    CHECK t0, 5
    csrr t0, cycleh
    CHECK t0, 5
    csrw minstret, x0
    li   t1, 7
    csrw minstreth, t1
    csrr t0, minstreth
    CHECK t0, 7
    csrr t0, instreth
    CHECK t0, 7
    csrr x0, mcycle             # timing-dependent: exercise the read path only
    csrr x0, cycle
    csrr x0, minstret
    csrr x0, instret
    csrr x0, time
    csrr x0, timeh
    NEXT                        # 11 write to read-only CSR -> illegal, mtval = insn
    la   s2, ill1
ill1:
    csrw cycle, x1
    CHECK s0, 1
    CHECK s3, 2
    la   t1, ill1
    bne  s5, t1, fail
    lw   t1, 0(s2)
    bne  s4, t1, fail
    NEXT                        # 12 unknown CSR -> illegal
    csrr t0, 0x7c0
    CHECK s0, 2
    CHECK s3, 2
    NEXT                        # 13 ECALL (11) and EBREAK (3)
    ecall
    CHECK s0, 3
    CHECK s3, 11
    ebreak
    CHECK s0, 4
    CHECK s3, 3
    NEXT                        # 14 MRET restores MIE from MPIE, sets MPIE; v2.2: priv <- MPP, MPP <- U
    li   t1, 0x1880             # MPP = M, MPIE = 1, MIE = 0
    csrw mstatus, t1
    la   t1, 1f
    csrw mepc, t1
    mret
    j    fail
1:  csrr t0, mstatus
    CHECK t0, 0x88
    csrw mstatus, x0
    NEXT                        # 15 unknown SYSTEM encoding -> illegal
    .word 0x00200073            # (URET: not implemented, M-mode only)
    CHECK s0, 5
    CHECK s3, 2
    NEXT                        # 16 misaligned jump target -> cause 0, mtval = target
    la   t1, 1f
    addi t1, t1, 2
    jalr x0, 0(t1)
1:  CHECK s0, 6
    CHECK s3, 0
    la   t1, 1b
    addi t1, t1, 2
    bne  s4, t1, fail
    NEXT                        # 17 fetch from non-cacheable space -> access fault (1)
    li   t1, 0x20000000
    jalr ra, 0(t1)              # handler resumes at ra
    CHECK s0, 7
    CHECK s3, 1
    li   t1, 0x20000000
    bne  s5, t1, fail
    NEXT                        # 18 simctrl PUTC
    li   t0, SIM
    li   t1, 'C'
    sw   t1, 4(t0)
    li   t1, '\n'
    sw   t1, 4(t0)

pass:
    li   t0, SIM
    li   t1, 1
    sw   t1, 0(t0)
1:  j    1b

fail:
    slli t1, gp, 1
    ori  t1, t1, 1
    li   t0, SIM
    sw   t1, 0(t0)
1:  j    1b

    .align 2
trap:                           # record cause/tval/epc, skip the instruction
    addi s0, s0, 1
    csrr s3, mcause
    csrr s4, mtval
    csrr s5, mepc
    addi t0, s5, 4
    li   t1, 1
    bne  s3, t1, 1f
    mv   t0, ra                 # fetch fault: return to the caller
1:  csrw mepc, t0
    mret
