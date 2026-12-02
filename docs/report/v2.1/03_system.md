# Caches {#cache}

Two 4 KB direct-mapped caches with 16-byte lines: a read-only I-cache and a write-back,
write-allocate D-cache. Unchanged in v2.1.

## Geometry

Capacity $C = 4096$ B, line $L = 16$ B, associativity $A = 1$:

$$N = \frac{C}{L \cdot A} = 256 \text{ lines}, \quad \text{index} = \log_2 N = 8, \quad
\text{offset} = \log_2 L = 4, \quad \text{tag} = 32 - 8 - 4 = 20 \text{ bits}$$

![Address split: tag addr[31:12], index addr[11:4], word addr[3:2].](../../figures/wave_cache_addr.svg){.half}

Data is 4 096 B (one RAMB36 on an FPGA), tags 256 × 20 bits (one RAMB18), valid and dirty bits are
flops so that reset and FENCE.I can clear them in one cycle.

## Why direct-mapped and 16-byte lines

* **Direct-mapped vs 2-way.** Two ways need a second tag compare and a way-select mux in the
  load-data path (about one more logic level on a critical path) plus replacement state. On
  CoreMark the measured miss rates were already low in v1 (D-cache 2.5 % of accesses, I-cache
  below 1.4 % of fetches), so 2-way would gain under 0.02 CPI.
* **Line size.** With single-beat transfers (v1), each word cost about 2 cycles, so
  $t_{miss} \approx 2 \cdot (L/4) + 2$ and 16 B lines cost about 10 cycles. With v2's bursts a
  line moves one beat per cycle after the address phase, and the I-cache restarts the core on the
  critical word (below). The average memory access time is
  $\text{AMAT} = t_{hit} + m \cdot t_{miss}$; for v1's I-side on CoreMark,
  $1 + 0.014 \times 10 \approx 1.14$ cycles.

## Pipeline contract

The RAMs are synchronous, so they are read one edge early: the core drives `addr_next` (the
address that will be in IF or MEM next cycle) and the tag compare happens on the registered RAM
outputs. The RAM is read-first: a store hit written at edge $e$ is invisible to a load that read
the same word at $e$, so the D-cache keeps a one-entry store-bypass register and merges it into
the next cycle's read data.

![I-cache: tag and data RAMs, hit logic, wrap-burst refill with a fill buffer for early restart.](../../figures/icache.svg){.full}

## I-cache: critical-word-first refill (v2)

After v2's compiler flags the CoreMark image grew from 14.5 KB to 35.9 KB and the 4 KB I-cache
missed far more: IF bubbles went from 132 k to 546 k cycles (30 iterations), 5.5 % of all
cycles. v2 refills a line with one 4-beat AXI4 **WRAP** burst that starts at the missing word,
and a 4-word fill buffer serves IF for every word already received (early restart): the core
resumes 2 cycles after the address is accepted. The wrap address rule, with $\text{LEN} + 1$ a
power of two and $M = 4 \cdot \text{LEN}$, is

$$\text{next} = (a \mathbin{\&} \lnot M) \mathbin{|} ((a + 4) \mathbin{\&} M)$$

Bursts plus critical-word-first cut CoreMark IF bubbles by 64 % (546 468 → 197 381) and raised
CoreMark/MHz by 3.7 %. FENCE.I clears all valid bits; a refill in flight is not marked valid
afterwards. A fetch from non-cacheable space raises an instruction access fault.

![I-cache refill state machine.](../../figures/fsm_icache.svg){.half}

## D-cache: write-back, write-allocate

![D-cache: hit logic, store bypass, burst refill and write-back, FENCE.I flush.](../../figures/dcache.svg){.full}

* A store hit takes one cycle and sets `dirty`.
* A miss refills with one 4-beat INCR burst; a dirty victim is first written back with one AW,
  four W beats and one B, the data RAM read one word ahead on each accepted beat.
* Uncached accesses (`0x2xxx_xxxx`) are exactly one bus transaction, so peripheral side effects
  such as FIFO pops happen exactly once.
* **Write-back vs write-through.** Stores are about 10 % of CoreMark instructions. Write-through
  would cost at least 2 bus cycles per store, about +0.2 to 0.25 CPI. Write-back makes them
  1 cycle.
* FENCE.I writes back every dirty line and invalidates; it is also how firmware makes
  instructions written as data visible to fetch, and how it hands buffers to the DMA.

![D-cache state machine: burst write-back and refill, uncached access, FENCE.I flush.](../../figures/fsm_dcache.svg){.half}

![D-cache clean-miss timing.](../../figures/wave_dcache_miss.svg){.full}

**Verification.** `test_icache`: a 6 000-fetch stream with loops and far jumps, every word
checked, every refill one WRAP burst starting at the model's critical word; FENCE.I in the middle
of a refill; random bus delays. `test_dcache`: 6 000 random byte/half/word operations on
conflict-heavy addresses, uncached accesses and FENCE.I flushes under random AXI back-pressure;
every load value and the **whole per-beat AXI log** must equal `DCacheModel`, and memory must
match after a final flush.

# Interconnect {#bus}

![AXI4 interconnect: 4-master round-robin arbiter, grant lock, address decoder, DECERR default slave and one register bridge per slave.](../../figures/interconnect.svg){.full}

A **shared-path** AXI4 interconnect: one transaction (single beat or burst) is in flight at a
time. Four masters (D-cache, I-cache, DMA, debug system bus) and fourteen slaves. Every slave sits
behind an `axil_reg_bridge`.

## Arbitration

$$\text{winner} = \text{first } m \text{ with } \text{req}[m] \text{ in the order } rr+1, rr+2, \ldots, rr \pmod{N_M}$$

The grant is combinational while idle, so a request is forwarded in the cycle it appears with no
arbitration bubble, then locked until the transaction's last handshake (RLAST for a read, B for a
write). Every master sees an atomic transaction and the slave select cannot change mid-burst.
The pointer is the last winner, so with $N$ masters each waits at most $N - 1$ transactions:
starvation-free.

![Interconnect arbitration: lock to RLAST or B.](../../figures/fsm_xbar.svg){.half}

## Why shared-path and not a full crossbar

A crossbar would let an I-cache refill overlap a D-cache peripheral access. For one in-order
core both caches miss rarely (I-cache below 1.4 % of fetches, D-cache 2.5 % of accesses on v1
CoreMark), so the expected overlap is far below 1 % of cycles, while a crossbar needs per-slave
arbiters and doubles the muxing. The DMA changes this argument: the v2 DMA analysis found that its
write burst can never overlap its own read burst on a shared bus (chapter [DMA](#dma)). A crossbar
becomes worth measuring once a second high-bandwidth master exists.

## The register bridge: one timing contract for every peripheral

![AXI burst to register bridge state machine.](../../figures/fsm_bridge.svg){.half}

The bridge turns the AXI channels into a one-cycle `req` strobe with `we/addr/wdata/wstrb`, and
expects read data the cycle after. It supports the AXI4 burst subset the masters use (ARLEN/AWLEN,
INCR and WRAP, RLAST/WLAST), one beat per cycle; LEN = 0 has exactly the v1 single-beat timing.
The AXI handshake rules (VALID must not wait for READY, hold until accepted, back-pressure on R and
B) exist in exactly one module and are verified once; each peripheral is then a plain register file.

![Bridge timing: request strobe, registered read data, response handshake.](../../figures/wave_axil_bridge.svg){.full}

**Verification.** `test_xbar`: two masters issue random single beats and 2/4-beat INCR and 4-beat
WRAP bursts with random byte strobes and random R/B back-pressure to two SRAM slaves and to
unmapped space. Every read is checked against a shadow memory updated in grant order; DECERR and
RDATA = 0 on every beat of an unmapped burst; RLAST/WLAST on every beat; no deadlock; round-robin
fairness. At system level every fetch, load and store of every test crosses it.

# Peripherals {#periph}

![UART, GPIO, timer, SPI and interrupt controller.](../../figures/peripherals.svg){.full}

All peripherals are register files behind the bridge, in the single `clk` domain.

## Shared building blocks

**Synchroniser.** Two flops, `ASYNC_REG`, on every asynchronous single-bit input (MTBF in chapter
[Architecture](#arch)). The SDC cuts the pad-to-first-flop path.

**FIFO.** Power-of-two depth, pointers with one extra wrap bit, so full and empty are told apart
without a counter:

$$\text{empty} \Leftrightarrow wp = rp, \qquad
\text{full} \Leftrightarrow wp_{msb} \ne rp_{msb} \wedge wp_{low} = rp_{low}$$

Read data falls through, so one register read pops and returns data. Push-when-full and
pop-when-empty are ignored.

## UART: 8N1, 16-byte FIFOs

One bit lasts $D = \text{BAUDDIV} + 1$ clocks:

$$\text{BAUDDIV} = \frac{f_{clk}}{\text{baud}} - 1 = \frac{100\,\text{MHz}}{115\,200} - 1 = 867 \quad (\text{error } 0.007\,\%)$$

8N1 tolerates roughly ±5 % total clock mismatch (half a bit over ten bits, shared by both ends),
so any divisor error below 1 % is safe. The receiver re-checks the start bit at its centre
($D/2$), which rejects glitches shorter than half a bit, then samples each data bit at its centre,
a margin of $\pm D/2$. A byte arriving with the RX FIFO full sets a sticky overrun flag. The
transmitter is a 10-bit shift register `{1, data, 0}`, LSB first. Weakness: a bad stop bit drops
the byte without a framing-error flag.

![UART frame timing.](../../figures/wave_uart_frame.svg){.full}

![UART receiver and transmitter state machines.](../../figures/fsm_uart_rx.svg){.half}

## GPIO: 32 pins, edge interrupts

$$\text{rise} = s \wedge \lnot s_d, \qquad \text{IP} \mathrel{|}= \text{rise} \wedge \text{IE}, \qquad \text{irq} = \lor\,\text{IP}$$

SET and CLR registers give atomic bit updates, so an interrupt handler and the main loop can each
change their own pins with one store and no read-modify-write race. Input latency is exactly two
clocks (synchroniser), plus one for the edge detector.

## Timer: `mtime`, `mtimecmp`, `msip`

$$\text{mtime} \mathrel{+}= 1 \text{ every } \text{PRESCALE} + 1 \text{ clocks}, \qquad
\text{mtip} = (\text{mtime} \ge \text{mtimecmp}) \text{ (unsigned 64-bit)}$$

These are the privileged-spec semantics. `mtip` is a level: it stays asserted until software
moves `mtimecmp`, so a missed edge is impossible. `mtimecmp` resets to all ones, so nothing fires
before it is programmed. The 64-bit compare value is written as HI = all ones, LO, then HI, the
standard idiom against a transient match.

## SPI master: modes 0 to 3

$$H = \text{CLKDIV} + 1 \text{ clocks per half period}, \qquad f_{sck} = \frac{f_{clk}}{2H}$$

A byte is 16 SCK edges; CPHA picks whether MISO is sampled on the leading or the trailing edge,
CPOL the idle level. **Timing argument for MISO:** MISO passes the 2-flop synchroniser, and the
slave changes it on the edge opposite the sampling edge, $H$ clocks before the sample, so
$H \ge 3$ (CLKDIV ≥ 2) guarantees a settled value. The reset value is 3.

![SPI mode 0 timing.](../../figures/wave_spi_mode0.svg){.full}

## Interrupt controller

$$\text{pending} = \text{src (registered once)}, \qquad \text{meip} = \lor(\text{pending} \wedge \text{enable}), \qquad
\text{CLAIM} = \text{lowest enabled pending source}$$

Registering `pending` cuts the path from every peripheral's status logic into the core's trap
decision, for one cycle of latency. Sources are level-sensitive with implicit completion: the
handler clears the cause in the peripheral and the level drops, so no COMPLETE register is needed.
Eight sources since v2 (UART, GPIO, SPI, accelerator, I²C, PWM, watchdog, DMA). Weakness: fixed
priority and no nesting support; a priority controller is the first v2.2 item.

![I²C master, PWM timer and windowed watchdog (v2).](../../figures/periph_v2.svg){.full}

## I²C master (v2)

Open drain: the block only pulls a line low or releases it, and reads back the real wired-AND
level through a synchroniser. Software issues byte commands (START, WRITE, READ, STOP, NACK), so
the CPU acts once per byte, not per bit. Every bus action has four phases of $\text{PRESCALE}+1$
clocks; SDA is sampled at the end of phase 1, the middle of the high phase.

**Clock stretching.** During phase 1 the phase counter reloads until SCL actually reads high, so a
target holding SCL low just pauses the master. The loop latency (one output flop plus two
synchroniser flops) adds three clocks:

$$T_{SCL} = 4 (\text{PRESCALE} + 1) + 3 \text{ clocks}$$

At 100 MHz, PRESCALE 249 gives 99.7 kHz and PRESCALE 61 gives 398.4 kHz. **Arbitration:** whenever
the master releases SDA to send a 1 and reads 0, another master owns the bus; both lines are
released and STATUS.AL is set (UM10204 §3.1.8).

![I²C master state machine.](../../figures/fsm_i2c.svg){.half}

Verification: a command-level golden model, a 24C02-style target and a bit-level bus decoder; the
cocotb test closes the open-drain loop every clock (DUT ∧ target ∧ a rogue master) and compares
every decoded bus event, RXDATA and the final target memory; random clock stretching; arbitration
loss at START and mid-address. System level: an 8-byte EEPROM write and read-back with a C++ I²C
target in the Verilator testbench.

## PWM timer, 4 channels (v2)

One 16-bit counter. Edge-aligned mode counts $0 \ldots \text{TOP}$: period $\text{TOP}+1$ ticks,
duty $\text{CMP}/(\text{TOP}+1)$. Center-aligned mode counts $0 \ldots \text{TOP} \ldots 1$: period
$2\,\text{TOP}$. The reference is `count < CMP` counting up and `count ≤ CMP` counting down;
because the centre-aligned sequence visits 0 and TOP once, on the way up, the +1 on the way down
gives each half exactly CMP high ticks, so duty is $\text{CMP}/\text{TOP}$ and the pulse is
symmetric about count 0.

TOP and CMP are double-buffered and copied at the period event, so a duty change never makes a runt
or double pulse. **Dead time:** whenever the reference changes, both pins of a complementary pair
go inactive for DEADTIME clocks before the new side turns on, so the two switches of a half-bridge
never conduct together. A pulse shorter than the dead time is swallowed. Measured on the SoC pins:
27/67-clock pulses, a 3-clock gap, zero overlap. Verification is a cycle-exact model in lockstep over
40 random scenarios (about 12 500 clocks), plus property checks for no shoot-through, duty and
every dead-time gap; adding one clock to the model's dead time makes both tests fail at the first
affected cycle.

## Windowed watchdog (v2)

| Cause | Trigger | Catches |
|---|---|---|
| TIMEOUT | counter reaches 0 | hang, dead loop, interrupt storm |
| EARLY | a correct kick while COUNT > WINDOW | a runaway loop that still contains the kick |
| BADKEY | KICK written with anything but `0xC0FFEE00` | a wild pointer landing on KICK |

A warning interrupt fires at a threshold so firmware can save a crash record. LOCK makes the
configuration read-only until a bite or power-on reset. The watchdog is reset only by `por` and its
15-clock `rst_o` resets the rest of the SoC, so STATUS.CAUSE tells rebooted firmware why it
rebooted. A debugger halt freezes the counter. Timeout is $\text{LOAD} + 1$ clocks after a kick.
Verified in lockstep with a cycle-exact model over 80 random scenarios (about 20 000 clocks) in
which all three causes occur.

| Block area (Sky130 HD, synthesis) | Cells | Area (µm²) | Flops |
|---|---|---|---|
| I²C | 523 | 4 367 | 99 |
| PWM, 4 channels | 1 821 | 14 247 | 297 |
| Watchdog | 1 019 | 8 078 | 172 |
| DMA, 2 channels (v2 rework) | 5 184 | 55 047 | 929 |
| JTAG DTM | 597 | 6 155 | 151 |
| Debug module | 1 142 | 8 753 | 164 |
| UART (v1, for scale) | 1 389 | 16 487 | 411 |
| SPI (v1, for scale) | 479 | 3 836 | 88 |

# DMA and scratchpad {#dma}

![Two-channel DMA, AXI master M2.](../../figures/dma.svg){.full}

**Why.** v1's accelerator computes a FIR 58× faster than software, but end to end it was only
7.8× faster: the CPU copied every operand in and every result out, one uncached access at a time.
A DMA moves blocks with AXI bursts while the CPU sleeps or works.

**Design.** Two channels share one engine and alternate per block (round-robin), so neither holds
the bus for more than one block (at most 16 beats each way). Per channel: source, destination,
count, element size per side (byte, half, word; truncate, zero- or sign-extend), incrementing or
fixed address per side (so a peripheral data register can be either end). Per block of
$n = \min(\text{COUNT}, 16)$ elements: one INCR read burst (or $n$ single reads from a fixed
source), then one INCR write burst with byte strobes (or $n$ single writes). An error response
stops the channel with STATUS.ERR.

**The write-beat datapath (reworked after v2's first version).** Destination byte $p$ of a block
belongs to element $j = (p - \text{DST} \bmod 4) / d_{sz}$, byte $i$ of it. Its value is source byte
$r_j + i$ of the read buffer if $i < s_{sz}$, otherwise the extension byte, with

$$r_j = \begin{cases} \text{SRC} \bmod 4 + j \cdot s_{sz} & \text{incrementing source} \\ 4j + \text{SRC} \bmod 4 & \text{fixed source} \end{cases}$$

The first version packed elements into a second 64-byte buffer. But on a shared bus the write
burst can never start before the read burst has ended, so that buffer bought no overlap. Computing
each write beat from the read buffer as it leaves gives the same transaction list and cycle counts
for **31 % less area** (79 788 → 55 047 µm²). A block of 8 would save 52 % at 16 % more cycles on
a 512-word copy; 16 stays the default.

![DMA channel state machine.](../../figures/fsm_dma.svg){.half}

**Coherence is software's job.** The DMA bypasses the write-back D-cache. Before a DMA reads SRAM,
firmware writes back dirty lines with FENCE.I, and it must not keep cached copies of a DMA
destination. The **8 KB uncached scratchpad** at `0x2001_0000` exists so that DMA buffers need no
flush at all.

## FIR end to end: what the speed-up is made of

16 taps × 256 samples, Q1.15; software baseline 56 647 cycles on v2 (cached SRAM):

| Variant (v2) | Cycles | Speed-up | Flush | DMA in | Engine | DMA out |
|---|---|---|---|---|---|---|
| CPU copies data (v1 method) | | 7.93× | | | | |
| A: cached SRAM + flush, one int16 per word | 2 474 | 22.9× | 333 | 602 | 994 | 530 |
| B: SRAM + flush, packed | 2 112 | 26.8× | 331 | 408 | 994 | 356 |
| C: scratchpad, one int16 per word | 2 133 | 26.6× | 1 | 601 | 993 | 533 |
| **D: scratchpad + packed** | **1 742** | **32.5×** | 1 | 399 | 993 | 343 |

Neither the scratchpad nor the packed view reaches 30× alone; together they do. The engine is now
57 % of the time, so the remaining ceiling is the engine itself: $56\,647 / 993 = 57\times$. On v2.1
the same hardware measures 30.2× (D) and 7.39× (CPU copies), lower only because the software
baseline loop runs faster on the v2.1 core.

**Honest caveats.** Variant D assumes the producer writes into the scratchpad. A CPU producing the
samples there pays uncached stores (the producer loop is untimed in every variant); an ADC or SPI
feeding it by DMA would not. A DMA copy is **not faster** than a cache-hot CPU `memcpy` (1 268 +
2 283 flush cycles vs 1 298); the DMA helps by freeing the CPU and with uncached targets. While the
DMA runs under WFI the core was clocked for 251 of 1 354 cycles.

**Verification.** A golden model of element and block semantics, final memory and the exact AXI
transaction list; 60 random single-channel programs over all 9 size pairs, sign and zero
extension, fixed and incrementing sides, unaligned starts and counts around block boundaries; 15
two-channel programs that must interleave in the model's order; mutation checks (disabling sign
extension or shifting one element both fail).

# MAC accelerator {#accel}

![Accelerator datapath: banked buffers, rotation, 4 MAC lanes, adder tree, round and saturate.](../../figures/accel.svg){.full}

## What it computes

Inputs are signed 16-bit (int16 or Q1.15), products 32-bit, accumulation 40-bit:

$$\text{DOT:} \quad \text{RESULT} = \text{sat}_{32}\Big(\big(\textstyle\sum_{i<\text{LEN}} X_i W_i + r\big) \gg s\Big)$$

$$\text{FIR:} \quad Y_n = \text{sat}_{16}\Big(\big(\textstyle\sum_{k<T} W_k X_{n+k} + r\big) \gg s\Big), \quad
0 \le n < \text{LEN}, \quad \text{LEN} + T - 1 \le 256$$

with $r = 2^{s-1}$ for $s > 0$ (round half up) and an optional ReLU after saturation. FIR is the
correlation form used by CNN layers (no kernel flip). In Q1.15 the product of two Q1.15 numbers is
Q2.30, and $s = 15$ returns it to Q1.15.

## Why a 40-bit accumulator: the overflow proof

$|x \cdot w| \le 2^{15} \cdot 2^{15} = 2^{30}$. With at most 256 terms,
$|\Sigma| \le 2^{8} \cdot 2^{30} = 2^{38}$. A signed accumulator needs 38 magnitude bits, one sign
bit and one more for the $-2^{38}$ edge: **40 bits**. Intermediate overflow is therefore
impossible; only the final value is rounded and saturated.

## Banked buffers

FIR needs $X_{n+k} \ldots X_{n+k+3}$ for arbitrary $n$, i.e. four consecutive elements from an
unaligned start. Consecutive elements always fall into four different banks ($e \bmod 4$ are
distinct), so one read per bank per cycle is enough. Bank $b$ serves element

$$e_b = \text{start} + ((b - \text{start}) \bmod 4), \quad \text{bank address} = e_b \gg 2, \quad
\text{lane} = (b - \text{start}) \bmod 4$$

W is always read from aligned starts ($k$ steps by 4), so lane $l$ is bank $l$.

**Packed bus view (v2).** With CTRL.PACK set, word $i$ of a buffer window is the pair
$\{e_{2i+1}, e_{2i}\}$, the memory layout of an `int16_t[]`, so $N$ samples take $N/2$ bus beats
and a DMA copies them word for word. It is free in the datapath: $2i$ is even, so elements $2i$ and
$2i+1$ sit in banks $2i \bmod 4$ and $2i \bmod 4 + 1$ of the same row; the Y buffer was split into
even and odd banks.

## Throughput

$$\text{FIR cycles} = \text{LEN} \cdot \lceil T/4 \rceil + 2, \qquad \text{DOT cycles} = \lceil \text{LEN}/4 \rceil + 2$$

The +2 is pipeline fill. The value is exposed in a CYCLES register and checked against the model in
every test job. Four lanes match the four-bank structure and use four DSP48s; eight lanes would
double banks and adder tree for a block that is bus-bound anyway.

![Accelerator job state machine.](../../figures/fsm_accel.svg){.half}

**Verification.** 40 random jobs (DOT and FIR, random LEN and T, shifts 0 to 31, ReLU), 20 % with
extreme ±32767 / −32768 inputs to force saturation, every output bit-exact against the model, plus
cycle counts, interrupt, W1C status, buffer read-back and the packed view.

# Debug: RISC-V debug 0.13.2 over JTAG {#debug}

![JTAG TAP, debug transport module, debug module and system-bus access.](../../figures/debug.svg){.full}

Stock OpenOCD 0.12 and GDB connect over JTAG and can halt, step, set software breakpoints, read and
write registers and memory, and reset the target.

## Why this subset

A debugger needs run control, register access, memory access and a reset. The spec offers two
ways to provide registers and memory: a program buffer (the core executes small sequences fed by
the debugger, which needs a debug-mode fetch path and a debug ROM), or **abstract register access
plus system-bus access** (registers through a port into the halted core, memory through a separate
AXI master). OnionSoC uses the second, with `progbufsize = 0`: a halt is just a pipeline freeze and
the core needs no new fetch path. OpenOCD supports it as-is.

The price: GDB cannot run `fence.i` on the target, so the core keeps memory consistent itself. It
writes back and invalidates the D-cache on halt and invalidates the I-cache on resume, which is why
a breakpoint written over the system bus is fetched correctly. There are no hardware triggers, so
breakpoints are software `ebreak`s and need writable memory (not the boot ROM).

## TAP, DTM and the clock-domain crossing

Standard 16-state IEEE 1149.1 TAP, 5-bit IR, IDCODE `0x10510D1B`, DTMCS and a 41-bit DMI register
`{addr[6:0], data[31:0], op[1:0]}`. TDO changes on the falling edge of TCK.

![JTAG TAP state machine.](../../figures/fsm_jtag_tap.svg){.half}

TCK has no relation to `clk`, so the DTM uses a **toggle handshake**: on Update-DR the TCK side
loads address, data and op, then flips `req_tgl`; the `clk` side double-flops it and starts one DM
access on a change, by which time the request fields have been stable for at least two `clk`
cycles. The response returns the same way with `ack_tgl`. Only one bit crosses in each direction;
each multi-bit bundle is sampled only while the protocol guarantees it is stable. This avoids the
classic bug of a multi-bit bus synchronised bit by bit. A scan that arrives while an access is in
flight returns status 3 (busy), sticky until `dmireset`, and the debugger then adds idle cycles.

## Debug module and core run control

The DM implements `data0`, `dmcontrol`, `dmstatus`, `hartinfo`, `haltsum0`, `abstractcs`,
`command` (Access Register only) and system-bus access with 8/16/32-bit sizes, auto-increment,
read-on-address and read-on-data. The core enters debug when a halt is requested (cause 3), a step
has completed (cause 4) or an `ebreak` executes with `dcsr.ebreakm` set (cause 1), setting `dpc` to
that instruction's PC; debug entry has priority over traps and interrupts are masked while
stepping. While halted, ID is held, the D-cache is flushed, and the register port muxes onto the
register file and the CSR port. `ndmreset` resets the rest of the SoC while the debugger stays
connected; the watchdog freezes while the core is halted.

## v2.1 fixes

New checks on the coverage build found two spec deviations, both invisible to OpenOCD:

1. **Clearing `dmactive` did not reset the module.** The spec says it resets the DM to its initial
   state; v2 kept DATA0, `sberror`, `sbbusyerror` and the SBA configuration. Now they reset.
2. **Wrong error for a 64-bit SBA access.** An unsupported size must report `sberror = 4`. The
   alignment check, which only knows sizes 0 to 2, also failed and won, so v2 reported 3. The size
   check now has priority.

## Honest limits

* **The system-bus port is not coherent with a running core.** The D-cache is write-back and SBA
  goes straight to the bus, so while the hart runs an SBA read of cacheable memory can be stale and
  an SBA write to a dirty line is lost on eviction. Peripheral registers are always exact; for SRAM,
  halt first (OpenOCD does).
* No hardware triggers (no ROM breakpoints, no watchpoints), no program buffer, single hart, no
  authentication.
* **The debug register port sets the core's worst timing path when the core is laid out alone**
  (81.6 MHz, chapter [Physical design](#physical)).
* Simulation only: Verilator plus real OpenOCD and GDB over a remote-bitbang socket.

**Verification.** `test_jtag_dtm` (6 tests: a 3 000-step random TMS walk against `TapModel`, IDs,
300 random DMI accesses, forced busy, failed ops, asynchronous TAP reset mid-scan). The system test
drives the full SoC through OpenOCD's remote-bitbang protocol: 45 checks including halt, GPR and
CSR access, 60 single steps each compared with the ISS (0 mismatches), software breakpoints, SBA
sizes, lanes, auto-increment and errors, halt from WFI, `ndmreset`, and since v2.1 the
`dmactive`, 64-bit SBA, unknown CSR, unimplemented DMI and `cmderr` cases. Then GDB itself: register
reads, `stepi`, `break` + `continue`, memory writes.

# Memories, boot and firmware {#mem}

* **`sdp_ram`**: the single RAM template (one write port, one synchronous read port, byte
  enables, no reset on the array), so the inference rules that give RAMB18/36 on an FPGA live in one
  place. It is read-first, which the D-cache corrects with its store bypass.
* **SRAM**: 64 KB, 16 K × 32, byte-writable. **Scratchpad**: 8 KB, uncached, shared by CPU, DMA
  and accelerator.
* **Boot ROM**: 4 KB at the reset vector, hand-written assembly. A GPIO pin selects between jumping
  to SRAM and loading firmware over the UART with a checksum. After loading it executes FENCE.I,
  because the payload was written with ordinary stores into the write-back D-cache and the I-cache
  would otherwise fetch stale SRAM. The system test streams the whole demo image through this path
  at 115 200 Bd and runs it.

![Boot ROM flow.](../../figures/fsm_bootrom.svg){.half}

* **Firmware** (`sw/`): own `crt0`, linker script, a minimal `printf` and runtime (no newlib),
  `soc.h` as the single source of the address map for C, the riscv-tests environment, CoreMark and
  Dhrystone ports, the demo, the v2 peripheral demos (FIR variants A to D), the debug target and the
  toggle-coverage firmware. Toolchain: `riscv64-unknown-elf-gcc` 13.2.
