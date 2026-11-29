# OnionSoC v1 — Architecture

## 1. Goals and constraints (the spec this design answers)

| Item | Target | Where it is addressed |
|---|---|---|
| ISA | RV32IM + Zicsr + Zifencei, machine mode only | `rtl/core/*`, riscv-tests rv32ui/rv32um |
| Pipeline | 5 stages, hazard detection + forwarding | `core.sv`, [core.md](../modules/core.md) |
| Branch prediction | 2-bit BHT + BTB | `bpred.sv`, [bpred.md](../modules/bpred.md) |
| Caches | 4 KB I$, 4 KB D$ (direct-mapped) | `icache.sv`, `dcache.sv`, [cache.md](../modules/cache.md) |
| Memory | 64 KB SRAM, 4 KB boot ROM | `sram.sv`, `bootrom.sv` |
| Interconnect | own AXI4-Lite with decoder + arbiter | `axil_xbar.sv`, `axil_reg_bridge.sv` |
| Peripherals | UART, GPIO, timer, SPI, interrupt controller | `rtl/periph/*` |
| Accelerator | fixed-point MAC / convolution | `mac_accel.sv`, [accel.md](../modules/accel.md) |
| Clocking | single clock domain, synchronous reset, 2-FF synchronisers on external inputs | `soc_top.sv`, `sync2.sv` |
| Performance | CPI ≤ 1.3 on CoreMark/Dhrystone | measured: 1.18 / 1.23 |
| Frequency | 100 MHz Artix-7, 50–100 MHz Sky130 | see report §7 |
| Area | < 15 k LUTs | measured: see report §7 |

## 2. Block diagram

```
                         ┌─────────────────────────────────────────────────────────────┐
                         │                    core (RV32IM, 5-stage)                    │
  irq_msip ─────────────►│  IF ──► ID ──► EX ──► MEM ──► WB                             │
  irq_mtip ─────────────►│  │ BHT/BTB   │ RF   │ ALU,MDU,CSR   │ load align             │
  irq_meip ─────────────►│  │           │      │ branch resolve│                        │
  mtime[63:0] ──────────►│  ▼                  ▼ trap commit   ▼                        │
                         │ I-cache 4 KB DM     (precise)     D-cache 4 KB DM WB/WA      │
                         └───────┬──────────────────────────────────┬──────────────────┘
                                 │ AXI4-Lite M1 (read only)         │ AXI4-Lite M0
                         ┌───────┴──────────────────────────────────┴──────────────────┐
                         │      axil_xbar: round-robin arbiter → address decoder        │
                         │      (+ internal DECERR slave for unmapped addresses)        │
                         └──┬──────┬──────┬──────┬──────┬──────┬──────┬──────┬──────┬───┘
                            │      │      │      │      │      │      │      │      │
                         bridge bridge bridge bridge bridge bridge bridge bridge bridge
                            │      │      │      │      │      │      │      │      │
                          ROM    SRAM   UART   GPIO  TIMER   SPI   INTC   MAC   SIMCTRL
                          4K     64K     │      │      │      │      ▲    ACCEL
                                         │      │      │      │      │      │
                                     rx/tx   gpio   mtip/    sck/    └─irq──┘ (uart,gpio,spi,acc)
                                             i/o    msip     mosi/miso/cs
```

## 3. Clocking, reset, CDC

* **One clock** (`clk`). No gated clocks, no derived clocks; the UART and SPI generate their bit
  timing with counters and clock-enables, so the whole design is a single synchronous domain.
* **Reset**: the external `rst_ni` (asynchronous, active low) passes a 2-flop synchroniser in
  `soc_top`; every flop inside uses it as a **synchronous, active-high** reset. Large RAM arrays and
  datapath registers are deliberately *not* reset (smaller, faster), only control state is.
* **Asynchronous inputs**: `uart_rx_i`, `spi_miso_i` and all 32 `gpio_i` bits pass `sync2`
  (2-FF, `ASYNC_REG`). They are single-bit level signals, so a 2-FF synchroniser is the correct
  structure (no multi-bit buses cross domains).

## 4. Memory map

Defined first, in [memory_map.md](memory_map.md). Cacheability is a pure function of `addr[31:29]`
(`0b000` → ROM/SRAM cached, otherwise uncached), which keeps the cache control path to a 3-bit compare.

## 5. Key design decisions (summary — reasoning is in each module doc)

| Decision | Alternatives considered | Why this one |
|---|---|---|
| Branches resolve in EX, 2-cycle mispredict penalty | resolve in ID (1-cycle) | ID resolution needs forwarding into ID + a comparator in the ID critical path; with a BTB most taken branches cost 0 cycles anyway |
| BTB lookup in IF, same cycle as I-cache | predict in ID | zero-bubble taken branches; IF has slack since the I-cache uses registered RAM outputs |
| Traps committed in EX | commit in WB | nothing older than EX can fault in v1, so EX commit is precise without a reorder buffer and saves two cycles of trap latency |
| Write-back D-cache | write-through | stores are ~10 % of instructions; write-through over AXI-Lite would cost ≈ +0.25 CPI |
| Multi-cycle MDU (MUL 2 cycles, DIV 34) | single-cycle multiplier | a 32×32 multiply in EX would set Fmax; 1 extra cycle per MUL costs ≈ 0.03 CPI on CoreMark |
| Shared-path AXI-Lite interconnect | full crossbar | single-issue core, caches rarely miss together; a crossbar costs ~2× the muxing for <1 % CPI |
| Speculative I-cache address (does not wait for D-cache stall) | stall-gated address | removes the D-cache hit logic from the I-cache RAM address path (critical path), costs 1 bubble per D-cache stall event (< 0.1 % CPI) |
| Register-mapped accelerator buffers (no DMA) | DMA engine | keeps v1 coherence-free; DMA is the first v2 item |
