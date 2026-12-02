# v2.1: split multiplier (carry-save in EX, final add in MEM)

## Why

v2 made multiplies single-cycle by putting a whole 33×33 multiplier in EX and
registering the 64-bit product into EX/MEM. That removed the v1 stall, but it put
the deepest logic in the core right behind EX's forwarding mux:

```
forwarding mux → partial products → reduction tree → 64-bit carry-propagate add → flop
```

A logic-level walk of the v2 Sky130 netlist gave **67 levels** on that path and 51 on
the next-deepest one. That is also why v2's "registered EX redirect" step gained no
Fmax: it shortened the redirect path, but the multiplier was right behind it.

## Idea

Multiplication is two different kinds of logic:

* **Reduction** (many partial products down to two vectors) can be done with 3:2
  carry-save adders. Each layer is one full-adder delay with no carry chain, and the
  number of layers grows with log₁.₅(N).
* **The final add** of the two vectors is a 64-bit carry-propagate adder: the only
  part with a long carry chain.

v2.1 keeps the reduction in EX and moves the final add to MEM, where a multiply had
nothing else to do (it never accesses memory).

```
EX : Booth encode b, 17 partial products of a, CSA tree 18 → 12 → 8 → 6 → 4 → 3 → 2
     register S (sum vector) and C (carry vector), S + C = product mod 2^64
MEM: P = S + C, pick P[31:0] (MUL) or P[63:32] (MULH, MULHSU, MULHU)
```

The maths (Booth digits, why one signed 33-bit product covers all four multiply
instructions, why every vector can be truncated to 64 bits) is in the header of
`rtl/core/mul.sv`.

## Where the vectors live

S goes into the EX/MEM `result` and `addr` fields (64 bits that a multiply does not
otherwise use) and C into one new 64-bit field `m_q.mul_c`. MEM adds them and the
selected half goes through the same result mux as load data.

## Cost: MULH* have load latency, MUL does not

The full product exists at the end of MEM, exactly like load data. Forwarding the 64-bit
MEM add into EX would put it back in front of EX's forwarding mux, which is the path this
change removes, so a consumer directly behind MULH/MULHSU/MULHU waits one cycle
(`ld_use` includes `ex_is_mul && mul_hi`). MUL's low word is different (below).

Measured on CoreMark (10 iterations):

| Variant | `-O2` | v2 flags |
|---|---|---|
| v2 (single-cycle multiply) | 2.710 | 3.145 |
| v2.1 C1 (load-latency multiply, with late branches) | 2.824 | 3.295 |
| v2.1 C2 (shipped: `MUL`'s low word forwarded through a separate 32-bit add) | 2.901 | 3.295 |

The compiler with the v2 flags schedules multiplies away from their consumers, so the
extra latency costs nothing there; at plain `-O2` it costs about 3 %. C2 recovers that:
the low 32 bits of S + C need only a 32-bit add of two flop outputs, which is forwarded
to the next instruction. MULH/MULHSU/MULHU need the carry out of the low half (the full
64-bit add) and keep load latency. Post-global-route STA put C2's register-to-register
slack at 4.14 ns against 3.93 ns for C1 (12.5 ns target, tt): the 32-bit add is not on
the critical path, so C2 ships.

## Area

Booth radix-4 halves the partial products (17 instead of 33) and the carry-save tree
avoids a second full adder. Core synthesis area (Yosys + ABC, Sky130 HD) went from
214 k µm² to 207 k µm² with C1 (212 k µm² for the shipped C2 with late branches).

## Verification

* `tb/cocotb/test_mul.py`: all four ops against Python big-integer products, corner
  operands (0, ±1, INT_MIN, all ones, alternating bits) and random pairs, checking
  `sum + carry` mod 2^64.
* The riscv-tests M suite, trace-compared against the ISS.
* A bit-exact Python model of the tree was used to prove which carry-save bits are
  constant zero (they are listed as toggle exclusions with that reasoning).
