# pmp.S — OnionSoC v2.2 directed test: U-mode and PMP (privileged spec §3.1, §3.7).
# Self-checking (gp = test number, EXIT code = failing test) and trace-compared
# instruction by instruction against model/iss.py, like the riscv-tests.
#
# Trap handler contract:
#   s0 = number of traps, s3 = last mcause, s4 = last mtval
#   ECALL from U (8) or a fetch fault (1): leave U-mode, continue in M at s10
#   anything else: skip the faulting instruction (mepc + 4), same mode
# Running code in U-mode: s10 = continuation, then "UCALL fn" (mepc = fn,
# MPP = U, MRET). U code returns with ECALL.

    .equ SIM, 0x2000F000
    .equ PMP_R, 1
    .equ PMP_W, 2
    .equ PMP_X, 4
    .equ PMP_TOR, 0x08
    .equ PMP_NA4, 0x10
    .equ PMP_NAPOT, 0x18
    .equ PMP_L, 0x80
    .equ SRAM_NAPOT, 0x04001FFF     # 0x1000_0000, 64 KB:  (base >> 2) | (size/8 - 1)

    .macro CHECK reg, val
    li   t6, \val
    bne  \reg, t6, fail
    .endm
    .macro NEXT
    addi gp, gp, 1
    .endm
    .macro UCALL fn, cont
    la   s10, \cont
    la   t0, \fn
    csrw mepc, t0
    li   t0, 0x1800
    csrc mstatus, t0            # MPP = U
    mret
    .endm
    .macro TRAPS n, cause
    CHECK s0, \n
    CHECK s3, \cause
    .endm

    .section .text.init
    .globl _start
_start:
    la   t0, trap
    csrw mtvec, t0
    li   gp, 1
    li   s0, 0

    # 1 U-mode with no PMP entry: every U access fails (spec: entries are
    #   implemented, none matches) -> the very first fetch faults
    UCALL u_ecall, 1f
1:  TRAPS 1, 1
    la   t1, u_ecall
    bne  s4, t1, fail

    # 2 grant SRAM RWX with the last entry (NAPOT), U runs and ECALLs (cause 8)
    NEXT
    li   t0, SRAM_NAPOT
    csrw pmpaddr7, t0
    li   t0, (PMP_NAPOT | PMP_R | PMP_W | PMP_X) << 24
    csrw pmpcfg1, t0
    UCALL u_ecall, 1f
1:  TRAPS 2, 8

    # 3 WARL: R = 0, W = 1 is stored as W = 0; bits 6:5 read 0; pmpaddr is 32 bits
    NEXT
    li   t0, 0x6A               # A = NA4, W, bits 6:5 set
    csrw pmpcfg0, t0
    csrr t1, pmpcfg0
    CHECK t1, 0x08              # A = TOR survives; W dropped (R = 0); bits 6:5 dropped
    csrw pmpcfg0, x0
    li   t0, -1
    csrw pmpaddr0, t0
    csrr t1, pmpaddr0
    CHECK t1, 0xFFFFFFFF
    csrr t1, pmpcfg2            # unimplemented entries read 0, no trap
    CHECK t1, 0
    csrr t1, pmpaddr12
    CHECK t1, 0
    CHECK s0, 2

    # 4 higher-priority entries: entry 0 NA4 read-only word, entry 1 TOR
    #   [no_lo, no_hi) is entry 2 (TOR, no access), entry 3 NAPOT 16 B read-only code (no X)
    NEXT
    la   t0, ro_word
    srli t0, t0, 2
    csrw pmpaddr0, t0
    la   t0, no_lo
    srli t0, t0, 2
    csrw pmpaddr1, t0           # lower bound of the TOR entry 2
    la   t0, no_hi
    srli t0, t0, 2
    csrw pmpaddr2, t0
    la   t0, nox_fn
    srli t0, t0, 2
    ori  t0, t0, 1              # 16-byte NAPOT: one trailing 1
    csrw pmpaddr3, t0
    li   t0, (PMP_NA4 | PMP_R) | ((PMP_TOR) << 16) | ((PMP_NAPOT | PMP_R) << 24)
    csrw pmpcfg0, t0            # entry 1 OFF (its pmpaddr is entry 2's lower bound)
    UCALL u_access, 1f
1:  CHECK s5, 0x600DF00D        # U read of the read-only word worked
    CHECK s6, 0                 # the denied load wrote nothing
    TRAPS 7, 8                  # store ro (7), load no (5), store no (7), load ROM (5), then ECALL
    CHECK s7, 0x11111111        # U store elsewhere in SRAM worked
    la   t1, ro_word
    lw   t2, 0(t1)
    CHECK t2, 0x600DF00D        # the denied store wrote nothing (v2.2: blocked in MEM)

    # 5 fetch from a readable but not executable region (entry 3) -> cause 1
    NEXT
    UCALL nox_fn, 1f
1:  TRAPS 8, 1
    la   t1, nox_fn
    bne  s4, t1, fail

    # 6 M-mode ignores unlocked entries
    NEXT
    la   t1, ro_word
    li   t0, 0x12345678
    sw   t0, 0(t1)
    lw   t2, 0(t1)
    CHECK t2, 0x12345678
    la   t1, no_lo
    lw   t2, 0(t1)
    CHECK s0, 8

    # 7 MPRV: M-mode loads/stores checked as MPP
    NEXT
    li   t0, (1 << 17)          # MPRV = 1, MPP = U (bits 12:11 = 0)
    csrs mstatus, t0
    li   t0, 0x1800
    csrc mstatus, t0
    la   t1, ro_word
    sw   t0, 0(t1)              # store access fault (7)
    TRAPS 9, 7
    li   t0, 0x1800             # MPP = M: back to full M rights
    csrs mstatus, t0
    sw   x0, 0(t1)
    CHECK s0, 9
    li   t0, (1 << 17)
    csrc mstatus, t0

    # 8 MRET to U clears MPRV
    NEXT
    li   t0, (1 << 17)
    csrs mstatus, t0
    UCALL u_ecall, 1f
1:  csrr t1, mstatus
    srli t1, t1, 17
    andi t1, t1, 1
    CHECK t1, 0
    TRAPS 10, 8

    # 9 U-mode privilege rules: M CSR, MRET, counters without mcounteren,
    #   WFI with TW = 1 are illegal (2); with mcounteren.CY the read works
    NEXT
    csrw mcounteren, x0
    li   t0, (1 << 21)          # TW
    csrs mstatus, t0
    UCALL u_priv, 1f
1:  TRAPS 15, 8                 # 4 illegal + ECALL
    li   t0, (1 << 21)
    csrc mstatus, t0
    li   t0, 7
    csrw mcounteren, t0
    csrr t1, mcounteren
    CHECK t1, 7
    UCALL u_cnt, 1f
1:  TRAPS 16, 8                 # no illegal this time, just the ECALL

    # 10 locked entry: enforced in M too, its cfg and addr ignore writes, and a
    #    locked TOR entry also locks the pmpaddr below it
    NEXT
    la   t0, lock_word
    srli t0, t0, 2
    csrw pmpaddr4, t0
    li   t0, (PMP_NA4 | PMP_R | PMP_L)
    csrs pmpcfg1, t0            # entry 4: locked, read-only
    la   t1, lock_word
    lw   t2, 0(t1)
    CHECK t2, 0xA5A5A5A5
    sw   x0, 0(t1)              # store access fault in M
    TRAPS 17, 7
    csrw pmpaddr4, x0           # ignored
    csrr t2, pmpaddr4
    srli t3, t1, 2
    bne  t2, t3, fail
    csrci pmpcfg1, 0x1F         # ignored (locked byte)
    csrr t2, pmpcfg1
    andi t2, t2, 0xFF
    CHECK t2, 0x91
    li   t0, 0x12345
    csrw pmpaddr5, t0           # entry 6 is not TOR-locked: write works
    li   t0, ((PMP_TOR | PMP_L) << 16)
    csrs pmpcfg1, t0            # entry 6: locked TOR [pmpaddr5, pmpaddr6), empty (pmpaddr6 = 0)
    csrw pmpaddr5, x0           # now locked by entry 6
    csrr t2, pmpaddr5
    CHECK t2, 0x12345

    # 11 a fetch fault in M from a locked non-executable entry; the PMP write
    #    refetches, so the very next fetch already sees the new rule
    NEXT
    la   t0, nox_m
    srli t0, t0, 2
    ori  t0, t0, 1
    csrw pmpaddr0, t0           # entry 0 reprogrammed: NAPOT 16 B over nox_m
    li   t0, (PMP_NAPOT | PMP_R | PMP_L)
    csrw pmpcfg0, t0            # (also turns entries 1..3 off)
    la   s10, 1f
    jal  ra, nox_m
1:  TRAPS 18, 1
    la   t1, nox_m
    bne  s4, t1, fail

pass:
    li   t5, SIM
    li   t6, 1
    sw   t6, 0(t5)
1:  j    1b

fail:
    li   t5, SIM
    slli t6, gp, 1
    ori  t6, t6, 1
    sw   t6, 0(t5)
1:  j    1b

# ------------------------------------------------------------- trap handler
    .align 2
trap:
    addi s0, s0, 1
    csrr s3, mcause
    csrr s4, mtval
    li   t5, 8
    beq  s3, t5, 1f
    li   t5, 1
    beq  s3, t5, 1f
    csrr t5, mepc               # skip the faulting instruction, same mode
    addi t5, t5, 4
    csrw mepc, t5
    mret
1:  csrw mepc, s10              # leave U: continue in M at s10
    li   t5, 0x1800
    csrs mstatus, t5
    mret

# ------------------------------------------------------------- U-mode code
u_ecall:
    ecall

u_access:
    li   s6, 0
    la   t1, ro_word
    lw   s5, 0(t1)              # allowed (R)
    sw   x0, 0(t1)              # store access fault
    la   t1, no_lo
    lw   s6, 0(t1)              # load access fault (TOR, no permission)
    sw   x0, 4(t1)              # store access fault
    lw   s6, 0(x0)              # boot ROM: no entry matches -> load access fault
    la   t1, rw_word
    li   t0, 0x11111111
    sw   t0, 0(t1)
    lw   s7, 0(t1)
    ecall

u_priv:
    csrr t0, mstatus            # illegal
    mret                        # illegal
    csrr t0, cycle              # illegal (mcounteren = 0)
    wfi                         # illegal (TW = 1)
    ecall

u_cnt:
    csrr x0, cycle              # read into x0: the value is not deterministic
    csrr x0, time
    csrr x0, instret
    ecall

    .align 4
nox_fn:                         # readable, not executable for U
    ecall
    nop
    nop
    nop
    .align 4
nox_m:                          # locked, not executable even for M
    ret
    nop
    nop
    nop

    .data
    .align 4
ro_word:   .word 0x600DF00D
    .align 4
no_lo:     .word 0, 0, 0, 0
no_hi:
    .align 4
rw_word:   .word 0
    .align 4
lock_word: .word 0xA5A5A5A5
