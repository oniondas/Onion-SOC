// simd.h — C intrinsics for the v2.2 packed-SIMD unit (a subset of the RISC-V P
// extension, draft 020; see rtl/core/simd.sv and docs/v2.2/simd.md).
//
// GCC 13 has no P mnemonics, so each intrinsic emits its encoding with `.insn`
// (r-type on OP-32, i-type on OP-IMM-32). The compiler still allocates the
// registers and schedules around them; only the mnemonic is spelled by hand.
//
//   funct7 of the r-type forms = 1 | f[3:0] | w[1:0]   (w = 10 for .B, 00 for .H)
//   imm12  of the i-type forms = 1 | f[2:0] | 0 | w-and-shamt[6:0]
//
// Types: a uint32_t holds 4 int8 / uint8 lanes or 2 int16 / uint16 lanes,
// lane 0 in the low bits (the memory order of a little-endian array).
#ifndef ONION_SIMD_H
#define ONION_SIMD_H
#include <stdint.h>

#define _P_R(f3, f7, a, b) ({ uint32_t _r; \
    __asm__ (".insn r 0x3B, " #f3 ", " #f7 ", %0, %1, %2" : "=r"(_r) : "r"(a), "r"(b)); _r; })
#define _P_RA(f3, f7, acc, a, b) ({ uint32_t _r = (acc); \
    __asm__ (".insn r 0x3B, " #f3 ", " #f7 ", %0, %1, %2" : "+r"(_r) : "r"(a), "r"(b)); _r; })
#define _P_I(f3, imm, a) ({ uint32_t _r; \
    __asm__ (".insn i 0x1B, " #f3 ", %0, %1, " #imm : "=r"(_r) : "r"(a)); _r; })

// ---- lane ALU (.B = 4 x 8 bit, .H = 2 x 16 bit)
#define padd_b(a, b)    _P_R(0, 0x42, a, b)
#define padd_h(a, b)    _P_R(0, 0x40, a, b)
#define psub_b(a, b)    _P_R(0, 0x62, a, b)
#define psub_h(a, b)    _P_R(0, 0x60, a, b)
#define psadd_b(a, b)   _P_R(0, 0x4A, a, b)
#define psadd_h(a, b)   _P_R(0, 0x48, a, b)
#define pssub_b(a, b)   _P_R(0, 0x6A, a, b)
#define pssub_h(a, b)   _P_R(0, 0x68, a, b)
#define psaddu_b(a, b)  _P_R(0, 0x5A, a, b)
#define psaddu_h(a, b)  _P_R(0, 0x58, a, b)
#define pmin_b(a, b)    _P_R(6, 0x72, a, b)
#define pmin_h(a, b)    _P_R(6, 0x70, a, b)
#define pminu_b(a, b)   _P_R(6, 0x76, a, b)
#define pminu_h(a, b)   _P_R(6, 0x74, a, b)
#define pmax_b(a, b)    _P_R(6, 0x7A, a, b)
#define pmax_h(a, b)    _P_R(6, 0x78, a, b)
#define pmaxu_b(a, b)   _P_R(6, 0x7E, a, b)
#define pmaxu_h(a, b)   _P_R(6, 0x7C, a, b)

// ---- shifts by an immediate, and PSEXT.H.B. The amount must be a literal
// 0..7 (.B) or 0..15 (.H); imm12 is written as a negative number (bit 11 = 1).
#define pslli_b(a, s)   _P_I(2, (-2048 + 0x008 + (s)), a)
#define pslli_h(a, s)   _P_I(2, (-2048 + 0x010 + (s)), a)
#define psrli_b(a, s)   _P_I(4, (-2048 + 0x008 + (s)), a)
#define psrli_h(a, s)   _P_I(4, (-2048 + 0x010 + (s)), a)
#define psrai_b(a, s)   _P_I(4, (-2048 + 0x408 + (s)), a)
#define psrai_h(a, s)   _P_I(4, (-2048 + 0x410 + (s)), a)
#define psext_h_b(a)    _P_I(2, (-2048 + 0x604), a)

// ---- dot products: [acc +] sum of lane products, wrapping modulo 2^32
#define pm4add_b(a, b)          _P_R(5, 0x42, a, b)          // int8  x int8
#define pm4addu_b(a, b)         _P_R(5, 0x52, a, b)          // uint8 x uint8
#define pm4addsu_b(a, b)        _P_R(5, 0x72, a, b)          // int8  x uint8
#define pm4adda_b(acc, a, b)    _P_RA(5, 0x46, acc, a, b)
#define pm4addau_b(acc, a, b)   _P_RA(5, 0x56, acc, a, b)
#define pm4addasu_b(acc, a, b)  _P_RA(5, 0x76, acc, a, b)
#define pm2add_h(a, b)          _P_R(5, 0x40, a, b)          // int16 x int16
#define pm2addu_h(a, b)         _P_R(5, 0x50, a, b)
#define pm2addsu_h(a, b)        _P_R(5, 0x70, a, b)
#define pm2adda_h(acc, a, b)    _P_RA(5, 0x44, acc, a, b)
#define pm2addau_h(acc, a, b)   _P_RA(5, 0x54, acc, a, b)
#define pm2addasu_h(acc, a, b)  _P_RA(5, 0x74, acc, a, b)

#endif
