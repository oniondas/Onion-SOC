# v2.1: FPGA build puts the register file and predictor back in LUT-RAM

## Why

v2 doubled the whole-SoC Artix-7 size (v1 ~7.0 k logic LUTs, v2 ~14 k). Most of that
was not the new peripherals. For clock gating, v2 writes the register file, BTB and
BHT as one flop group per entry, each behind its own clock gate:

```
for each entry i:  clk_gate(en = we && addr == i) → always_ff @(gclk) q[i] <= wd
```

On the ASIC that is what saves the clock power. On the FPGA build (`ONION_NO_CG`) the
gates are removed and every entry becomes a flop with an enable, read through a big
mux. Synthesis cannot see a memory in that, so:

* register file: 32 × 31 words → **992 flops** plus two 32:1 read muxes per bit
* BTB + BHT: **~2 490 flops** plus their read muxes

v1 wrote these as plain arrays, which mapped to distributed RAM (LUT-RAM).

## Change

Under `ifdef ONION_NO_CG`, `regfile.sv` and `bpred.sv` use a plain array with one
synchronous write port and asynchronous reads, the form FPGA tools recognise as
distributed RAM:

```systemverilog
logic [31:0] ram [32];
always_ff @(posedge clk) if (we) ram[wa] <= wd;
assign raw1 = ram[ra1];     // read ports straight from the array
assign raw2 = ram[ra2];
```

* Register file: two read ports → RAM32M cells. x0 is forced to zero by the read logic
  (word 0 may hold anything, the decoder never writes it); write-through to a same-cycle
  read is kept in the mux after the array, as in the ASIC form.
* BTB: `{tag, target[31:2], unc, ret}` per entry in one array; only the valid bits stay
  in flops, because they need a reset.
* BHT: 256 × 2 bits, read at the lookup PC and read-modify-written at the update PC.

The ASIC netlist is unchanged (the `else` branch of the `ifdef` is the v2 code). The
ISA tests and system tests are run on both builds.

## Result (whole SoC, Yosys `synth_xilinx`, Artix-7, same script for both)

| | v2 | v2.1 |
|---|---|---|
| Logic LUTs | 13 916 | **11 344** (−18 %) |
| Flip-flops | 8 338 | **5 030** (−40 %) |
| LUT-RAM cells | 688 | 789 |
| BRAM tiles / DSP48 | 49 / 8 | 49 / 8 |

`syn/soc_xc7.sh` was fixed to parse both Yosys `stat` formats and to count CARRY4;
both columns above come from the fixed script, so they differ slightly from the v2
numbers in GENERATIONS.md that the old script produced.

LUTs + LUT-RAM is now about 12.1 k, inside the original < 15 k LUT target with room
for the v2.2 blocks. The remaining growth over v1 is the v2 peripherals, DMA and debug.

## Verification

* All riscv-tests and the late-branch test trace-match the ISS on the `ONION_NO_CG`
  build (72/72).
* System tests (demo, CoreMark, Dhrystone, v2 peripherals, JTAG debug) on both builds.
