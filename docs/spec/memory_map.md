# OnionSoC v1 — Memory Map and Interrupt Map

This document was written **before any RTL** and is the single source of truth for
addresses. `rtl/top/soc_pkg.sv`, `model/soc_map.py` and `sw/common/soc.h` all mirror it.

## 1. Top-level map

The 32-bit address space is split by the top nibble (`addr[31:28]`) so the bus
decoder needs only a 4-bit compare at the first level, and by `addr[15:12]` inside
the peripheral region (4 KB per peripheral).

| Region          | Base          | Size   | End           | Cacheable | Access        | Slave # |
|-----------------|---------------|--------|---------------|-----------|---------------|---------|
| Boot ROM        | `0x0000_0000` | 4 KB   | `0x0000_0FFF` | yes (I/D) | R/X           | 0       |
| On-chip SRAM    | `0x1000_0000` | 64 KB  | `0x1000_FFFF` | yes (I/D) | R/W/X         | 1       |
| UART            | `0x2000_0000` | 4 KB   | `0x2000_0FFF` | no        | R/W (32-bit)  | 2       |
| GPIO            | `0x2000_1000` | 4 KB   | `0x2000_1FFF` | no        | R/W           | 3       |
| Timer (CLINT-like) | `0x2000_2000` | 4 KB | `0x2000_2FFF` | no       | R/W           | 4       |
| SPI master      | `0x2000_3000` | 4 KB   | `0x2000_3FFF` | no        | R/W           | 5       |
| Interrupt ctrl  | `0x2000_4000` | 4 KB   | `0x2000_4FFF` | no        | R/W           | 6       |
| MAC accelerator | `0x2000_5000` | 4 KB   | `0x2000_5FFF` | no        | R/W           | 7       |
| Sim control     | `0x2000_F000` | 4 KB   | `0x2000_FFFF` | no        | W             | 8       |
| *anything else* | —             | —      | —             | —         | DECERR        | default |

Rules:
* Cacheable ⇔ `addr[31:28] ∈ {0x0, 0x1}`. Everything at `0x2xxx_xxxx` bypasses the D-cache
  and is accessed with exactly one AXI-Lite transaction per load/store (side effects are safe).
* Instruction fetch from a non-cacheable region is not supported (raises instruction access fault).
* Reset vector: `0x0000_0000` (Boot ROM). Firmware is linked at `0x1000_0000` (SRAM).
* SRAM sizes are aliased modulo their size inside their 256 MB window; software must not rely on it.

## 2. Register maps (all registers 32-bit, word-aligned; byte/half writes are merged with WSTRB)

### 2.1 UART (`0x2000_0000`)
| Off | Name   | R/W | Description |
|-----|--------|-----|-------------|
| 0x00 | TXDATA | W  | write byte [7:0] into 16-entry TX FIFO (dropped if full) |
| 0x04 | RXDATA | R  | [7:0] byte, [31] = 1 if FIFO was empty (reading pops) |
| 0x08 | STATUS | R  | [0] tx_full [1] tx_empty [2] rx_valid [3] rx_full [4] rx_overrun (sticky, W1C) [5] tx_busy |
| 0x0C | CTRL   | R/W| [0] tx_en [1] rx_en [2] rx_irq_en [3] tx_empty_irq_en |
| 0x10 | BAUDDIV| R/W| clocks per bit − 1 (reset 867 → 115200 Bd @ 100 MHz) |

### 2.2 GPIO (`0x2000_1000`)
| Off | Name   | R/W | Description |
|-----|--------|-----|-------------|
| 0x00 | OUT    | R/W | output value |
| 0x04 | OE     | R/W | output enable (1 = drive) |
| 0x08 | IN     | R   | synchronised input value (2-FF) |
| 0x0C | IE     | R/W | rising-edge interrupt enable per pin |
| 0x10 | IP     | R/W1C | rising-edge pending per pin |
| 0x14 | SET    | W   | OUT |= wdata |
| 0x18 | CLR    | W   | OUT &= ~wdata |

### 2.3 Timer (`0x2000_2000`, CLINT-compatible layout subset)
| Off | Name        | R/W | Description |
|-----|-------------|-----|-------------|
| 0x00 | MSIP       | R/W | [0] machine software interrupt |
| 0x08 | MTIMECMP_LO| R/W | |
| 0x0C | MTIMECMP_HI| R/W | |
| 0x10 | MTIME_LO   | R/W | free-running counter, +1 every (PRESCALE+1) clocks |
| 0x14 | MTIME_HI   | R/W | |
| 0x18 | PRESCALE   | R/W | reset 0 |
`mtip = (mtime >= mtimecmp)` (unsigned 64-bit). Reset: mtimecmp = all ones.

### 2.4 SPI master (`0x2000_3000`)
| Off | Name   | R/W | Description |
|-----|--------|-----|-------------|
| 0x00 | DATA   | R/W | write starts an 8-bit transfer; read returns last received byte |
| 0x04 | STATUS | R   | [0] busy [1] done (sticky, cleared by write to DATA or W1C) |
| 0x08 | CTRL   | R/W | [0] CPOL [1] CPHA [2] done_irq_en [3] lsb_first |
| 0x0C | CLKDIV | R/W | SCK half-period = CLKDIV+1 clocks (reset 3 → 12.5 MHz @ 100 MHz) |
| 0x10 | CS     | R/W | [0] cs_n output value (reset 1) |

### 2.5 Interrupt controller (`0x2000_4000`)
Sources (level-sensitive, active high): 1 = UART, 2 = GPIO, 3 = SPI, 4 = Accelerator. Source 0 is reserved (no interrupt).
| Off | Name    | R/W | Description |
|-----|---------|-----|-------------|
| 0x00 | PENDING| R   | raw (synchronised) source levels, bit i = source i |
| 0x04 | ENABLE | R/W | per-source enable |
| 0x08 | CLAIM  | R   | id of highest-priority (lowest id) enabled pending source, 0 if none |
| 0x0C | PRIO_TH| R/W | reserved for v2 (reads 0) |
`meip = |(PENDING & ENABLE)` → core `mip.MEIP`. Completion is implicit: the handler clears the
cause in the peripheral (level-sensitive), so no COMPLETE register is needed.

### 2.6 MAC / convolution accelerator (`0x2000_5000`)
Data format: signed 16-bit (Q1.15 or plain int16), products 32-bit, 40-bit accumulators.
| Off   | Name   | R/W | Description |
|-------|--------|-----|-------------|
| 0x000 | CTRL   | R/W | [0] start (self-clearing) [1] mode: 0 = dot product, 1 = FIR/1-D convolution [2] irq_en [3] relu |
| 0x004 | STATUS | R/W1C | [0] busy [1] done (sticky) |
| 0x008 | LEN    | R/W | dot: N pairs (1..256); FIR: number of outputs (1..256−TAPS+1) |
| 0x00C | TAPS   | R/W | FIR taps T (1..256), constraint LEN + T − 1 ≤ 256 |
| 0x010 | SHIFT  | R/W | arithmetic right shift s (0..31) applied with round-half-up before saturation |
| 0x014 | RESULT | R   | dot-product result (saturated to int32) |
| 0x018 | CYCLES | R   | cycles taken by the last operation (for benchmarking) |
| 0x400 | WBUF[256] | R/W | weights / FIR coefficients, int16 in bits [15:0] of each word |
| 0x800 | XBUF[256] | R/W | input samples, int16 |
| 0xC00 | YBUF[256] | R   | FIR outputs, int16 sign-extended to 32 bits |

* Dot mode: `RESULT = sat32( (Σ_{i<LEN} XBUF[i]·WBUF[i] + r) >>> s )`, `r = s ? 1<<(s−1) : 0`.
* FIR mode: `YBUF[n] = sat16( (Σ_{k<T} WBUF[k]·XBUF[n+k] + r) >>> s )` for `n < LEN`, then optional ReLU.
  (This is correlation-form convolution, the form CNN layers use.)
* 4 MAC lanes ⇒ one dot step of 4 products per clock. Exact maths in `docs/modules/accel.md`.

### 2.7 Sim control (`0x2000_F000`) — simulation only, harmless in silicon
| Off | Name  | R/W | Description |
|-----|-------|-----|-------------|
| 0x00 | EXIT | W   | write `(code<<1)|1` → testbench ends; code 0 = PASS (riscv-tests `tohost` convention) |
| 0x04 | PUTC | W   | [7:0] printed directly by the testbench (fast console) |

## 3. Core-local interrupt map (mip/mie bits)
| Bit | Name | Source |
|-----|------|--------|
| 3   | MSIP | Timer.MSIP[0] |
| 7   | MTIP | Timer: mtime ≥ mtimecmp |
| 11  | MEIP | Interrupt controller |
Priority when several are pending: MEI > MSI > MTI (RISC-V privileged spec order).

## 4. CSRs implemented (machine mode only)
`mstatus (MIE, MPIE, MPP=11 hard-wired)`, `misa (RV32IM)`, `mie`, `mip`, `mtvec (direct + vectored)`,
`mscratch`, `mepc`, `mcause`, `mtval`, `mhartid=0`, `mvendorid=0`, `marchid=0`, `mimpid=1`,
`mcycle[h]`, `minstret[h]`, `cycle[h]/instret[h]/time[h]` read-only shadows. Unknown CSR → illegal instruction.
