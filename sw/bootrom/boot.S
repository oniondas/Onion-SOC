# boot.S — OnionSoC boot ROM (4 KB @ 0x0000_0000), hand-written assembly
#
# Boot flow:
#   1. reset: sp = top of SRAM, mtvec = rom_trap (spin + report)
#   2. GPIO_IN[0] == 0  → "boot from SRAM": jump to 0x1000_0000
#      (simulation / FPGA bitstream with SRAM pre-initialised)
#   3. GPIO_IN[0] == 1  → UART loader:
#        print "OSOC\n", then receive  'O''S''O''C' len[4 LE]  payload[len]
#        store payload at 0x1000_0000, echo 32-bit byte-sum checksum (4 bytes LE),
#        FENCE.I (write back D-cache, invalidate I-cache), jump to 0x1000_0000
# Written in assembly so it needs no stack, no .data and fits in ~300 bytes.

    .equ SRAM_BASE, 0x10000000
    .equ SRAM_TOP,  0x10010000
    .equ UART,      0x20000000
    .equ GPIO,      0x20001000
    .equ SIM,       0x2000F000

    .section .text.init
    .globl _start
_start:
    li   sp, SRAM_TOP
    la   t0, rom_trap
    csrw mtvec, t0
    li   t0, GPIO
    lw   t1, 8(t0)              # GPIO_IN
    andi t1, t1, 1
    bnez t1, uart_boot
    li   t0, SRAM_BASE
    jr   t0

uart_boot:
    li   s0, UART
    li   t0, 3
    sw   t0, 12(s0)             # CTRL = tx_en | rx_en (baud from reset value or strap)
    li   a0, 'O'
    jal  putc
    li   a0, 'S'
    jal  putc
    li   a0, 'O'
    jal  putc
    li   a0, 'C'
    jal  putc
    li   a0, '\n'
    jal  putc
    # ---- wait for magic "OSOC" (sliding match)
    li   s1, 0                  # last 4 bytes received
1:  jal  getc
    slli s1, s1, 8
    or   s1, s1, a0
    # compare as received order O,S,O,C  → s1 = 'O'<<24|'S'<<16|'O'<<8|'C'
    li   t0, 0x4F534F43
    bne  s1, t0, 1b
    # ---- length (4 bytes, little endian)
    li   s3, 0
    li   t1, 0
2:  jal  getc
    sll  a0, a0, t1
    or   s3, s3, a0
    addi t1, t1, 8
    li   t2, 32
    bne  t1, t2, 2b
    # ---- payload
    li   s4, SRAM_BASE          # dst
    li   s5, 0                  # checksum
    add  s6, s4, s3             # end
3:  beq  s4, s6, 4f
    jal  getc
    sb   a0, 0(s4)
    add  s5, s5, a0
    addi s4, s4, 1
    j    3b
    # ---- echo checksum
4:  mv   s7, s5
    li   s8, 4
5:  andi a0, s7, 0xFF
    jal  putc
    srli s7, s7, 8
    addi s8, s8, -1
    bnez s8, 5b
    fence.i                     # make the freshly written code visible to fetch
    li   t0, SRAM_BASE
    jr   t0

# putc(a0): spin while TX FIFO full, then write. Clobbers t0.
putc:
    lw   t0, 8(s0)
    andi t0, t0, 1
    bnez t0, putc
    sw   a0, 0(s0)
    ret

# getc() -> a0: spin until RX byte available. Clobbers t0.
getc:
    lw   a0, 4(s0)
    bltz a0, getc               # bit 31 = FIFO empty
    andi a0, a0, 0xFF
    ret

# Unexpected trap in ROM: report mcause through sim-control and spin.
    .align 2
rom_trap:
    csrr t0, mcause
    slli t0, t0, 1
    ori  t0, t0, 1
    li   t1, SIM
    sw   t0, 0(t1)
6:  j    6b
