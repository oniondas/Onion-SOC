# OpenLane (Sky130 HD) — hardening the OnionSoC core

`core/` is an OpenLane 2 design directory for the RV32IM core (`rtl/core/*`: pipeline, decoder,
ALU, MDU, CSR, branch predictor, register file) as one hard macro.

* `core/src/core_rtl.v` is the core elaborated to plain Verilog-2005 by Yosys 0.71
  (`proc; memory -nomap; write_verilog`), because the Yosys inside some OpenLane images cannot
  parse SystemVerilog packages and packed structs. It is **not** a gate netlist: OpenLane still
  does the synthesis. Regenerate it with `make -C syn/openlane` (below).
  It was checked by swapping it into the Verilator SoC model: all 50 ISA/CSR tests and the demo pass.
  (With `SYNTHESIS` defined, the simulation-only BHT initialisation is dropped, so the demo's cycle
  count differs by a few tens of cycles: different early branch predictions, same results.)
* `core/core.sdc`: 10 ns clock; the cache side of the core's interface is budgeted as 30 % of the
  period on each I/O, since the caches are outside the macro.
* `core/config.json`: OpenLane 2 configuration.

Run (OpenLane 2):
```
openlane --pdk sky130A --scl sky130_fd_sc_hd syn/openlane/core/config.json
```

Why the core and not the whole SoC: the SoC's 64 KB SRAM, the 2 × 4 KB caches and the
accelerator buffers are RAMs, which need SRAM macros (OpenRAM / sky130_sram_macros).
Built from standard-cell flip-flops they would be about 600 k cells.
