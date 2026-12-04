# v2.2: packed SIMD (a subset of the RISC-V P extension)

## Why

The MAC accelerator (v1, tuned in v2.1) is the fast way to run a long FIR or a
large dot product: 4 MACs per clock, 30× the CPU on a long filter. It has a
fixed cost per call, though. The operands have to be copied into its buffers
(by the CPU or the DMA), it has to be started and polled, and the results read
back. For the short kernels a microcontroller actually runs (a 64-element int8
dot product, one neuron of a small quantised layer, an 8- or 16-tap filter) that
overhead is larger than the work. The benchmark below measures it: on a
64-element int8 dot product the accelerator, fed by CPU stores, is **2.7× slower
than plain RV32IM**.

Packed SIMD attacks the same arithmetic from the other side. It works inside the
normal instruction stream on data already in registers: four int8 or two int16
lanes per 32-bit register, so one instruction does four multiply-adds. There is
no set-up, so it wins exactly where the accelerator loses. This is what the
Cortex-M4/M33 DSP extension (`SMLAD`, `QADD8`, `USADA8`) is for, and what CMSIS-NN
builds its int8 kernels from.

## Which instructions, and why these encodings

RISC-V's answer is the **P extension**. It is still a draft. Rather than inventing
custom opcodes, v2.2 implements **37 instructions of one pinned draft**: John
Hauser's draft 020 (March 2026), with that draft's encodings and semantics. When
P is ratified the encodings may move. Following a real draft still means the
semantics are the ones a toolchain will target, and the subset was chosen by the
kernels, not by what was easy to build. `misa.P` stays 0: this is a subset of a
draft, and it does not claim P compliance.

| Group | Instructions | Notes |
|---|---|---|
| Wrapping add / sub | `PADD.B/H`, `PSUB.B/H` | lane-wise, carries do not cross lanes |
| Saturating | `PSADD.B/H`, `PSSUB.B/H` (signed), `PSADDU.B/H` (unsigned) | audio mixing, image accumulation |
| Min / max | `PMIN`, `PMINU`, `PMAX`, `PMAXU` `.B/H` | `PMAX.B x, 0` is an int8 ReLU on 4 values |
| Shifts by immediate | `PSLLI`, `PSRLI`, `PSRAI` `.B/H` | requantisation (`>>`), scaling |
| Widening | `PSEXT.H.B` | int8 → int16 in each halfword |
| int8 dot products | `PM4ADD[A][SU\|U].B` | `rd = [rd +] a0·b0 + a1·b1 + a2·b2 + a3·b3` |
| int16 dot products | `PM2ADD[A][SU\|U].H` | `rd = [rd +] a0·b0 + a1·b1` |

`A` means the instruction also adds `rd` (accumulate). No suffix means both
operands are signed. `SU` means rs1 is signed and rs2 unsigned (int8 weights
times uint8 pixels). `U` means both are unsigned. Draft 020 defines the sums to
wrap modulo 2^32. Older drafts' `KMADA` saturated, but draft 020's `PM2ADDA`
does not, and this follows draft 020.

Encodings, all on the RV64 "-32" major opcodes, which RV32 leaves unused:

    OP-32     (0111011), bit 31 = 1:  f = [30:27], w = [26:25]  (00 = .H, 10 = .B)
      funct3 000   f 0000 PADD   0010 PSADD   0110 PSADDU   1000 PSUB   1010 PSSUB
      funct3 110   f 1100 PMIN   1101 PMINU   1110 PMAX     1111 PMAXU
      funct3 101   f[0] = accumulate; f[3:1] 000 signed, 010 U, 110 SU
    OP-IMM-32 (0011011), bit 31 = 1, bit 27 = 0:  f = [30:28], [26:20] = 0001sss (.B) / 001ssss (.H)
      funct3 010   f 000 PSLLI;   [31:20] = 1110_0000_0100: PSEXT.H.B
      funct3 100   f 000 PSRLI,   f 100 PSRAI

Every other encoding in those two opcodes stays an illegal instruction. The
decoder test checks this exhaustively: all 65,536 funct3 × funct7 × rs2-field
combinations of both opcodes, against the ISS. Exactly 1,033 of them are legal.

## How it works

### Lane ALU (one cycle, in EX)

`rtl/core/simd.sv` computes every lane in parallel: four 8-bit lanes and two
16-bit lanes, both always, with a final mux on the width. It sits beside the ALU
and writes back through the same EX result path, so the forwarding is the ALU's.
For an n-bit lane (n = 8 or 16):

* **Signed saturating add.** Form s = a + b in n+1 bits (sign-extend both).
  Overflow happened iff s[n] ≠ s[n−1]. If so, the true sum is out of range in the
  direction of s[n]. Clamp to −2^(n−1) if s[n] = 1, else to 2^(n−1) − 1.
  Subtraction is the same with a − b.
* **Unsigned saturating add.** s = a + b in n+1 bits (zero-extend). A carry out
  s[n] = 1 means the sum exceeds 2^n − 1, so clamp to all ones.
* **Shifts** use only the low 3 (or 4) bits of the immediate. The encoding cannot
  express a larger amount, so no lane ever shifts by ≥ n.

### Dot products (result at the end of MEM, like MUL)

The expensive part of a dot product is four multiplies and a five-input add
(four products plus the accumulator). Done naively in EX, that would set the
core's critical path. Instead it reuses the split multiplier v2.1 introduced for
`MUL`:

1. **One multiplier per lane, covering all signedness modes.** Each operand is
   extended to n+1 bits: sign-extended if that operand is signed, zero-extended
   if unsigned. A signed (n+1)×(n+1) product of those is the exact product in
   every mode: SS, SU and UU. So the unit has four 9×9 and two 17×17 signed
   multipliers, and no mode muxes inside them.
2. **Every term is exact modulo 2^32.** int8 × int8 fits 16 bits, uint8 × uint8
   fits 16, and uint16 × uint16 fits 32. Sign-extending (or truncating) each
   product to 32 bits therefore loses nothing modulo 2^32, which is the
   precision the result is defined in.
3. **5 → 2 with carry-save adders.** p0, p1, p2, p3 and the accumulator (0 when
   not accumulating) go through three levels of 3:2 compressors
   (s = x ⊕ y ⊕ z, c = maj(x, y, z) << 1):

        l1 = csa(p0, p1, p2)
        l2 = csa(p3, acc, l1.s)
        l3 = csa(l1.c, l2.s, l2.c)      → S, C with S + C = the result (mod 2^32)

   That is three XOR-majority levels after the multipliers and no carry chain.
4. **S and C ride in the fields a `MUL` already uses** (`m_q.result` and
   `m_q.mul_c`). MEM's existing adder finishes `S + C` for both. There is no new
   adder in MEM, and the result forwards exactly like `MUL`: from MEM to the
   very next instruction.

The consequence that matters for kernels: **back-to-back accumulation into one
register runs at one instruction per cycle.** `PM4ADDA.B a3, …` followed by
another `PM4ADDA.B a3, …` gets its accumulator from MEM's forward.

### The third register read

An accumulating dot product reads three registers: rs1, rs2 and rd. The
register file got a third read port (`ra3 = rd`), with the same write-through
bypass as the other two. On the FPGA this costs no extra LUT-RAM. The register
file is built from RAM32M primitives, which have three read ports plus a
read/write port, and v2.1 used only two of them. The hazard logic got the matching
third terms: forwarding from MEM and WB into the accumulator (`fwd_c`), and a
load-use stall when a load in EX writes the accumulator of the instruction in ID
(`lu_c`).

## Results

`sw/simdbench`, mcycle, data in the D-cache, same model as the regression. Every
SIMD and accelerator result is checked bit-exact against the scalar code.

| Kernel | RV32IM | SIMD | Accelerator (end to end) |
|---|---|---|---|
| int8 dot product, 64 elements | 469 cycles | 136 (**3.4×**) | 1,286 (0.36×) |
| int8 dot product, 256 elements | 1,808 | 286 (**6.3×**) | 4,734 (0.38×) |
| Q15 FIR, 16 taps × 256 samples | 30,439 | 7,574 (**4.0×**) | 5,877 (5.2×) |
| int8 FC layer 64 → 16, ReLU, requantised | 7,444 | 1,345 (**5.5×**) | n/a |

What the numbers say, without spin:

* **On short int8 kernels SIMD is the right tool.** The accelerator loses to plain
  RV32IM there, because copying the operands into it with CPU stores costs more
  than the arithmetic.
* **On the FIR the accelerator still wins**, even fed by the CPU, and it wins by
  much more with the v2.1 scratchpad and packed DMA path (28.7× in
  `sw/v2demo`). The SIMD FIR has a fixed cost per output (a 16-tap window is 8
  dot products, plus the odd/even buffer select and the saturation), and the
  accelerator streams. Long filters belong on the accelerator.
* **The dot-product loop is load-bound, not MAC-bound.** Each `PM4ADDA.B` needs
  two loads. The core has one load port, so 16 elements per loop pass take 8
  loads + 4 MACs + 3 overhead instructions. A dual-issue or 64-bit load would be
  the next step, and that is a v3 question.
* The compiler does not emit these instructions (GCC 13 has no P support). The
  kernels use the intrinsics in `sw/common/simd.h`. They are `.insn` wrappers, so
  register allocation and scheduling are still the compiler's.

Area and Fmax on the Artix-7 are in [RESULTS.md](RESULTS.md), from the Vivado
run of this commit.

## Not built, stated plainly

* **Most of P.** Draft 020 has a few hundred instructions: pair (register-pair)
  forms for RV32, high-half multiplies, averaging, narrowing shifts with
  rounding, bit-reverse, CLZ per lane, the 64-bit accumulators. These 37 are what
  the int8/Q15 kernels above need.
* **Saturating dot products.** Draft 020 doesn't have them for these forms
  either. A kernel that can overflow 32 bits must split the sum. At int8 that
  takes more than 130,000 maximal terms, so it does not come up in practice.
* **No compiler support.** Intrinsics only.

## Verification

| What | How | Result |
|---|---|---|
| Golden model | `model/psimd.py`, written from the draft's lane semantics with unbounded Python integers, clamped or wrapped explicitly. It shares none of the RTL's tricks (n+1-bit sums, the one-multiplier signedness trick, carry-save), so agreement checks those tricks. Self-check: all 37 encoders decode back | pass |
| Unit test | `tb/cocotb/test_simd.py`: every byte pair for every 8-bit lane op (all 65,536), every byte × shift amount, every byte pair as a dot-product term in all three signedness modes, extremes with accumulators near the wrap, 16-bit corners plus random operands. 262,570 evaluations | pass |
| Decoder | `tb/cocotb/test_decoder.py`: OP-32 and OP-IMM-32 swept exhaustively (65,536 encodings). Legal iff the model decodes it, and the ISS agrees | 1,033 legal, pass |
| ISS | `model/iss.py` executes the subset through `psimd.py` | — |
| Directed | `sw/tests/onion/simd.S` (generated by `gen_simd.py`): every instruction on corner and random operands, then pipeline hazards run twice (the second pass from a warm I-cache, so the instructions really are back to back). The hazards: accumulation chains, accumulator from MEM / WB / register file, load → accumulator, load → rs1, dot → ALU / store / dot / `MULH`, `MUL` → accumulator, aliasing, rd = x0, illegal P-shaped encodings. 244 self-checks, and the retirement trace matches the ISS line by line | pass |
| Test strength | Three mutants of the new hazard logic were built: MEM forward of the accumulator removed, WB forward removed, load-use stall on the accumulator removed. `simd.S` fails on each. The first version of the test missed the load-use mutant, because cold I-cache misses spaced the instructions out. That is why the hazard section now runs twice | caught 3/3 |
| System | `sw/simdbench`: the benchmark above, bit-exact checks | pass, both models |
| Application | `sw/tinyml`: a whole int8 MNIST CNN, every logit vs the Python golden model ([tinyml.md](tinyml.md)) | pass, both models and the board; 4.16× |
| Regression | everything else, ASIC-style and FPGA-style models | `scripts/regress_all.sh` |
