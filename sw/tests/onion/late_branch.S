# late_branch.S — OnionSoC v2.1 directed test: conditional branches fed by the
# load directly ahead of them ("late branches", resolved in MEM, core.sv).
# Self-checking (gp = test number, EXIT code = failing test) and trace-compared
# instruction by instruction against model/iss.py like the riscv-tests.
#
# What it covers, and why each case exists:
#   1  all six conditions, taken and not taken, signed/unsigned edge values,
#      operand from the load in rs1, in rs2, and in both (beq a0, a0)
#   2  byte/half loads: the compare must see the sign/zero-extended value
#   3  the instruction behind a late branch (Y), one of each class:
#      ALU, load, store, multiply  -> proceed speculatively
#      CSR, JAL, JALR, branch, divide, ECALL  -> wait one cycle in EX
#   4  wrong-path Y is a store: a mispredicted late branch must kill it
#      (memory must be unchanged), trained both ways so both mispredict
#      directions occur
#   5  Y raises an exception (misaligned load) while the branch is unresolved:
#      Y is replayed and traps exactly once, only on the correct path
#   6  the feeding load misses in the D-cache (pipeline frozen while the
#      branch waits in EX)

    .equ SIM, 0x2000F000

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
    la   s1, data

    # ---- 1: every condition, taken / not taken ---------------------------
    # (each pair: a load, then the branch using it; falling through = fail
    #  for the taken cases, branching = fail for the not-taken cases)
    lw   a0, 0(s1)              # -1
    lw   a1, 4(s1)              # 1
    lw   a2, 0(s1)
    blt  a2, a1, 1f             # -1 < 1 signed: taken
    j    fail
1:  lw   a2, 0(s1)
    bltu a2, a1, fail           # 0xffffffff < 1 unsigned: not taken
    lw   a2, 4(s1)
    bge  a2, a0, 1f             # 1 >= -1: taken
    j    fail
1:  lw   a2, 4(s1)
    bgeu a2, a0, fail           # 1 >= 0xffffffff unsigned: not taken
    lw   a2, 4(s1)
    beq  a1, a2, 1f             # load in rs2
    j    fail
1:  lw   a2, 4(s1)
    bne  a2, a1, fail
    lw   a2, 8(s1)              # 0x80000000
    beq  a2, a2, 1f             # both operands from the load
    j    fail
1:  lw   a2, 8(s1)
    bne  a2, a2, fail
    lw   a2, 8(s1)
    blt  a2, a0, 1f             # INT_MIN < -1
    j    fail
1:  lw   a2, 8(s1)
    bltu a2, a0, 1f             # 0x80000000 < 0xffffffff
    j    fail
1:  lw   a2, 12(s1)             # 0
    beqz a2, 1f
    j    fail
1:  lw   a2, 12(s1)
    bnez a2, fail
    NEXT

    # ---- 2: narrow loads --------------------------------------------------
    lb   a2, 16(s1)             # 0x80 -> -128
    bgez a2, fail
    lbu  a2, 16(s1)             # 128
    bltz a2, fail
    lh   a2, 18(s1)             # 0xff00 -> -256
    li   a3, -256
    bne  a2, a3, fail
    lhu  a2, 18(s1)
    beq  a2, a3, fail
    NEXT

    # ---- 3: the instruction behind a late branch --------------------------
    lw   a2, 4(s1)
    beqz a2, fail
    addi a4, a2, 41             # ALU          -> 42
    lw   a2, 4(s1)
    beqz a2, fail
    lw   a5, 0(s1)              # load         -> -1
    lw   a2, 4(s1)
    beqz a2, fail
    sw   a4, 20(s1)             # store        -> [20] = 42
    lw   a2, 4(s1)
    beqz a2, fail
    mul  a6, a4, a5             # multiply     -> -42
    lw   a2, 4(s1)
    beqz a2, fail
    csrw mscratch, a4           # CSR          (waits)
    lw   a2, 4(s1)
    beqz a2, fail
    jal  ra, 1f                 # JAL          (waits)
    j    fail
1:  la   t0, 2f
    lw   a2, 4(s1)
    beqz a2, fail
    jalr x0, 0(t0)              # JALR         (waits)
    j    fail
2:  lw   a2, 4(s1)
    beqz a2, fail
    bnez a2, 1f                 # branch       (waits)
    j    fail
1:  lw   a2, 4(s1)
    beqz a2, fail
    div  a7, a6, a2             # divide       (waits) -> -42
    lw   a2, 4(s1)
    beqz a2, fail
    ecall                       # ECALL        (waits), handler skips it
    li   t1, 42
    bne  a4, t1, fail
    lw   t2, 20(s1)
    bne  t2, t1, fail
    li   t1, -42
    bne  a6, t1, fail
    bne  a7, t1, fail
    csrr t2, mscratch
    li   t1, 42
    bne  t2, t1, fail
    li   t1, 1
    bne  s0, t1, fail           # exactly one trap (the ECALL)
    NEXT

    # ---- 4: wrong-path stores are killed ----------------------------------
    # the flag alternates 1,0,1,0..., so the branch mispredicts in both
    # directions; the store on the fall-through path must only happen when
    # the branch really falls through
    li   t3, 16                 # iterations
    li   t4, 0                  # expected count of fall-through stores
    sw   x0, 24(s1)             # store counter in memory
    sw   x0, 28(s1)             # flag
4:  lw   a2, 28(s1)
    bnez a2, 5f                 # late branch
    sw   t3, 32(s1)             # Y on the fall-through path
    lw   t5, 24(s1)
    addi t5, t5, 1
    sw   t5, 24(s1)
    addi t4, t4, 1
5:  lw   a2, 28(s1)
    xori a2, a2, 1
    sw   a2, 28(s1)
    addi t3, t3, -1
    bnez t3, 4b
    lw   t5, 24(s1)
    bne  t5, t4, fail
    li   t1, 8
    bne  t4, t1, fail
    lw   t5, 32(s1)             # last fall-through store was with t3 = 2
    li   t1, 2
    bne  t5, t1, fail
    NEXT

    # ---- 5: Y traps while the branch is unresolved ------------------------
    # taken branch: the misaligned load is on the wrong path -> no trap
    li   s0, 0
    lw   a2, 4(s1)
    bnez a2, 1f
    lw   t1, 1(s1)              # misaligned, wrong path
1:  bnez s0, fail
    # not-taken branch: the misaligned load is on the right path -> one trap
    lw   a2, 12(s1)
    bnez a2, fail
    lw   t1, 2(s1)              # misaligned, right path
    li   t1, 1
    bne  s0, t1, fail
    li   t1, 4                  # mcause = load address misaligned
    bne  s3, t1, fail
    NEXT

    # ---- 6: the feeding load misses in the D-cache -------------------------
    la   s2, far                # a different cache line, not touched yet
    lw   a2, 0(s2)
    beqz a2, fail
    lw   a2, 1024(s2)           # another line, another miss
    bnez a2, fail
    NEXT

    j    pass

trap:                           # count, record cause, skip the instruction
    addi s0, s0, 1
    csrr s3, mcause
    csrr t0, mepc
    addi t0, t0, 4
    csrw mepc, t0
    mret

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

    .data
    .align 4
data:
    .word 0xffffffff            #  0
    .word 1                     #  4
    .word 0x80000000            #  8
    .word 0                     # 12
    .byte 0x80, 0               # 16
    .half 0xff00                # 18
    .word 0                     # 20 store target
    .word 0                     # 24 counter
    .word 0                     # 28 flag
    .word 0                     # 32
    .align 12
far:
    .word 7
    .space 1020
    .word 0
