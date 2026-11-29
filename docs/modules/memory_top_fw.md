# Memories, top level and firmware — `sdp_ram`, `sram`, `bootrom`, `soc_top`, `sw/`

---

## 1. `sdp_ram` — the one RAM template

`rtl/mem/sdp_ram.sv`: simple dual-port (1 write port, 1 read port), synchronous read, per-byte
write enables. The cache data and tag arrays and the accelerator buffers all use this one module,
so the inference rules that make both Yosys and Vivado infer RAMB18/36 live in one place: read in a
clocked `always_ff`, no reset on the array. The SRAM uses the same coding style inline (§2).

**Read-first semantics.** A read and a write to the same address on the same edge return the
*old* data. The D-cache relies on this and corrects for it with its store-bypass register
(cache.md §3).

## 2. `sram` — 64 KB, byte-writable

A 16 K × 32 single-port synchronous RAM with byte enables, behind an `axil_reg_bridge`. On Artix-7 that is 16 RAMB36. In simulation
`+sram=<file.hex>` preloads it, so tests start in SRAM without the UART loader.

## 3. `bootrom` — 4 KB at the reset vector 0x0000_0000

Contents: `sw/bootrom/boot.S`, hand-written assembly (296 bytes). No stack, no `.data`.
```
reset:  sp ← top of SRAM, mtvec ← rom_trap
        GPIO_IN[0] = 0 → jump 0x1000_0000                  (SRAM pre-initialised: sim/FPGA)
        GPIO_IN[0] = 1 → UART loader:
            print "OSOC\n";  wait for magic "OSOC";  len ← 4 bytes LE
            payload → 0x1000_0000;  echo 32-bit byte-sum checksum (LE)
            FENCE.I  (D-cache write-back + I-cache invalidate);  jump 0x1000_0000
```
**Why the FENCE.I.** The payload is written with ordinary stores, which land in the write-back
D-cache. The I-cache would otherwise fetch stale SRAM. FENCE.I is the architectural way to make
stores visible to instruction fetch (Zifencei), and v1 implements it as "flush D$, invalidate I$"
(cache.md §4–5). The system test `uart boot` streams the full demo image at 115200 Bd
through this path and runs it.

## 4. `soc_top`

* **Reset**: `rst_ni` (asynchronous, active-low) → 2 flops → `rst` (synchronous, active-high) used by
  every flop. Assertion takes effect within 2 clocks; de-assertion is synchronous to `clk`, so no
  flop sees a reset release near its clock edge (no recovery/removal problem).
* Masters: M0 = D-cache, M1 = I-cache. Slaves 0–8: ROM, SRAM, UART, GPIO, TIMER, SPI, INTC, ACCEL,
  SIMCTRL, as base/mask parameters of `axil_xbar` matching [memory_map.md](../spec/memory_map.md).
* Interrupt wiring: timer → `mtip`/`msip`; UART/GPIO/SPI/ACCEL `irq` → INTC sources 1–4 →
  `meip`. `mtime` is passed to the core for the `time` CSR.

## 5. Firmware (`sw/`)

| Piece | What | Why |
|---|---|---|
| `common/crt0.S` | `_start`: gp, sp, zero `.bss`, `mtvec = trap_entry`, call `main`, then wait for UART TX to drain and write EXIT | Own boot code, no newlib. Draining before EXIT keeps the last printed line. |
| `common/link.ld` | `.text/.rodata/.data/.bss` in SRAM at 0x1000_0000, stack at top of SRAM | Image is loaded straight into SRAM, so `.data` needs no copy loop. |
| `common/lib.c` | `printf` (%d %u %x %X %s %c with width/zero-pad, `l` ignored), `putstr`, `memcpy/memset/strlen`, UART I/O | Smallest library the demo and benchmarks need. |
| `common/soc.h` | register addresses + `csr_read/write` macros | Single source of the map for C. |
| `tests/env/` | riscv-tests `riscv_test.h` for this SoC (EXIT via simctrl) | Run the unmodified upstream test sources. |
| `bench/coremark/` | own `core_portme.c/h` (timer = `mcycle`, 100 MHz) | Upstream CoreMark sources are untouched. |
| `bench/dhrystone/` | shim headers + `onion_dhry.c` driver | Dhrystone 2.1 from riscv-tests' benchmark folder. |
| `demo/main.c` | UART banner; FIR + DOT on accelerator vs software (bit-exact and timed); 3 timer interrupts; accelerator interrupt via INTC; software interrupt; SPI loop-back; GPIO | The integration demo required by the spec. |

Toolchain: `riscv64-unknown-elf-gcc 13`, `-march=rv32im_zicsr -mabi=ilp32 -O2` (`_zifencei` added where FENCE.I is used).
`scripts/elf2hex.py` converts ELF to the `$readmemh` word format used by `+sram=` and the boot ROM.
