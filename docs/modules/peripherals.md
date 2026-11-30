# Peripherals — `uart`, `gpio`, `timer`, `spi`, `intc`, `fifo`, `sync2`, `simctrl`

Files: `rtl/periph/*.sv`. Register maps: [memory_map.md §2](../spec/memory_map.md).
Every peripheral sits behind an `axil_reg_bridge` (interconnect.md §4): a one-cycle `req` strobe,
registered read data the next cycle. The whole SoC is one clock domain, so baud and SCK timing come
from counters and clock enables, never from derived clocks.

---

![peripheral block diagrams](../figures/peripherals.svg)

## 1. `sync2` — 2-FF synchroniser

Used on `uart_rx_i`, `spi_miso_i`, all 32 `gpio_i` bits and (in `soc_top`) `rst_ni`.

```
MTBF = e^(t_r/τ) / (T_w · f_clk · f_data)
```
With one full period of resolution time (t_r ≈ 10 ns at 100 MHz) and τ ≈ 50 ps, the exponent is
≈ 200, so the MTBF is astronomically large. A single flop has t_r ≈ 0 and would be unsafe.
`ASYNC_REG = "TRUE"` keeps the pair in one slice on Xilinx parts.
Every synchronised signal is a **single-bit level**. The GPIO bits are 32 independent single-bit
signals with no bus coherence requirement, so per-bit 2-FF synchronisation is correct.
The SDC cuts the pad → first-flop path (`set_false_path -from` those ports).

## 2. `fifo` — synchronous FIFO

Power-of-two depth, pointers with one extra wrap bit:
```
empty ⇔ wp = rp            full ⇔ wp[MSB] ≠ rp[MSB] ∧ wp[low] = rp[low]
```
This distinguishes full from empty without a counter. Read data is first-word fall-through,
so a register read pops and returns the data in the same access. Push-when-full and
pop-when-empty are ignored, never corrupting state. `test_fifo` checks this against a Python
`deque` with random push/pop, including both illegal cases.

## 3. `uart` — 8N1, 16-byte TX and RX FIFOs

![UART frame](../figures/wave_uart_frame.svg)

![UART RX FSM](../figures/fsm_uart_rx.svg)

![UART TX FSM](../figures/fsm_uart_tx.svg)

**Baud.** One bit lasts `D = BAUDDIV + 1` clocks:
```
BAUDDIV = f_clk / baud − 1 = 100 MHz / 115200 − 1 = 867   (error 0.007 %)
```
8N1 tolerates roughly ±5 % total mismatch (half a bit over 10 bits, split between both ends), so
any divisor error under 1 % is comfortably safe.

**RX.** A falling edge on the synchronised line starts a frame. The start bit is **re-checked at its
centre (D/2)**, which rejects glitches shorter than half a bit. Each data bit is then sampled at its
centre (every D clocks), giving ±D/2 timing margin. A stop bit of 0 is a framing error: the byte is
dropped without a status flag (v1 has no framing-error bit). A byte that arrives with the RX FIFO full sets the sticky `rx_overrun` (W1C).

**TX.** A 10-bit shift register `{1, data[7:0], 0}`, LSB first; `tx_o` idles high.

**Interrupt.** `irq = rx_irq_en ∧ rx_valid ∨ tx_empty_irq_en ∧ tx_empty ∧ ¬tx_busy` (level, INTC source 1).

`test_uart` (3 tests): TX bit timing against `model/uart_model.py` at random divisors; TX → RX
loop-back of random bytes; FIFO full/empty flags; glitch rejection; overrun; interrupt.
At system level the UART boot loader (`+uart_load=`) streams a whole program into SRAM at
115200 Bd and the boot ROM verifies the checksum.

## 4. `gpio` — 32 bits, output enable, edge interrupts

```
in_s = sync2(gpio_i)      rise = in_s ∧ ¬in_d       IP |= rise ∧ IE    (sticky, W1C)
irq  = |IP
```
`SET`/`CLR` registers give **atomic** bit updates. An interrupt handler and the main loop can each
change their own pins with one store, without a read-modify-write race. Input latency is exactly
2 clocks (checked by `test_gpio`), plus one more for the edge detector.

## 5. `timer` — CLINT-style `mtime` / `mtimecmp` / `msip`

```
mtime += 1 every PRESCALE+1 clocks         mtip = (mtime ≥ mtimecmp)   (unsigned 64-bit)
```
These are exactly the privileged-spec semantics. `mtip` is a **level**: it stays asserted until
software moves `mtimecmp` forward, so a missed edge is impossible. `mtimecmp` resets to all ones,
so no interrupt fires before software programs it. The 64-bit value is written as two 32-bit
halves. Software writes HI = 0xFFFF_FFFF first, then LO, then HI. That is the standard idiom to
avoid a transient compare match. `MSIP[0]` drives `mip.MSIP` directly.
The CSR `time`/`timeh` reads the same counter (csr in core_units.md §5).

`test_timer`: counting with prescaler, 64-bit compare including the carry from LO into HI, mtip
level semantics, msip, read-back.

## 6. `spi` — master, modes 0–3, 8-bit frames

![SPI FSM](../figures/fsm_spi.svg)

![SPI mode 0 timing](../figures/wave_spi_mode0.svg)

```
H = CLKDIV + 1 clocks per SCK half-period       f_sck = f_clk / 2H   (reset: 12.5 MHz)
a byte = 16 SCK edges e = 0..15; even e = leading edge, odd e = trailing edge
CPHA = 0: MOSI set up before edge 0; sample MISO on leading, shift MOSI on trailing edges
CPHA = 1: shift MOSI on leading, sample MISO on trailing edges
SCK idles at CPOL and toggles on every edge
```
**Timing argument for MISO.** MISO passes `sync2` (2-clock latency). The slave changes MISO on the
edge opposite to the sampling edge, i.e. H clocks before we sample. So with **H ≥ 3 (CLKDIV ≥ 2)**
the synchronised value has settled when it is sampled. The register doc gives this limit, and the
reset value is 3.

`done` (sticky) and the optional done interrupt (INTC source 3) signal the end of a byte. `CS` is a
plain software-controlled output, so multi-byte transactions keep CS low between bytes.

`test_spi`: all 4 modes × MSB/LSB-first against a behavioural slave that shifts on the opposite
edge (the textbook mode definitions). Checks both received bytes, the SCK idle level, CS and the
interrupt. At system level, `sw/demo` runs an SPI loop-back through the testbench board model.

## 7. `intc` — PLIC-lite

```
pending = src (registered once)      meip = |(pending ∧ enable)
CLAIM   = lowest-numbered enabled pending source (0 = none)
```
* Registering `pending` once cuts the combinational path from every peripheral's status logic into
  the core's trap decision, at the cost of 1 cycle of interrupt latency.
* **Level-sensitive with implicit completion.** The handler clears the cause in the peripheral (reads
  RX data, W1Cs GPIO IP, …) and the level drops, so no COMPLETE register or in-service state is
  needed. Fixed priority is fine for 4 sources with short handlers; programmable priority and
  threshold are reserved for v2.

`test_intc`: random source/enable patterns against a model (pending, claim order, meip, source 0
never pends). System level: the demo takes an accelerator-done interrupt through INTC → MEIP.

## 8. `simctrl` — simulation control

`EXIT` (+0x0): writing `(code << 1) | 1` raises `exit_valid` / `exit_code`. This is the
riscv-tests "tohost" convention (0 = pass, otherwise the failing test number). `PUTC` (+0x4) prints a
byte via `$write` without the baud delay. In silicon it is a few flops and is harmless. The SDC marks
the exit ports false-path.
