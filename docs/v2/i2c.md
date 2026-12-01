# v2 block B1: I²C master (`rtl/periph/i2c.sv`)

## Why
Most sensors, EEPROMs, RTCs and PMICs on a small board use I²C. v1 had no way to
talk to them other than bit-banging GPIO, which costs about 40 CPU instructions per
bit and gets the open-drain rules wrong as soon as a target stretches the clock.

## Design

![I2C, PWM and watchdog block diagrams](../figures/periph_v2.svg)

![I2C master FSM](../figures/fsm_i2c.svg)

* **Open drain.** The block only drives a pin low (`scl_oe`/`sda_oe` = 1) or lets go.
  It reads back the real wired-AND line levels through a 2-flop synchroniser.
* **Byte commands.** Software writes TXDATA, then CMD with any of STA, WR, RD, STO and
  NACK. One command moves one byte plus its ACK, optionally framed by a (repeated)
  START and/or STOP. The CPU therefore acts once per byte, not once per bit. This is the
  same model OpenCores' `i2c_master` and most MCU I²C blocks use; the RTL here is
  written from the I²C specification (UM10204), not from that code.
* **Bit engine.** Every bus action has 4 phases of `PRESCALE+1` clocks:

  | | ph0 | ph1 | ph2 | ph3 |
  |---|---|---|---|---|
  | data bit | SCL low, SDA changes | SCL high | SCL high | SCL low |
  | START | SDA high | SCL high | SDA falls | SCL low |
  | STOP | SCL low, SDA low | SCL high | SDA rises | bus free |

  SDA is sampled at the end of ph1, which is the middle of the high phase.
* **Clock stretching.** During ph1 the phase counter reloads until the synchronised
  SCL actually reads high. A target holding SCL low therefore just pauses the
  master, and the high phase always lasts a full quarter period after the real rise.
  The cost is the loop latency (1 output register plus 2 synchroniser flops):
  `T_SCL = 4·(PRESCALE+1) + 3` clocks. At 100 MHz, PRESCALE 249 gives 99.7 kHz and
  PRESCALE 61 gives 398.4 kHz.
* **Arbitration.** Whenever the master releases SDA to send a 1 (address and data bits,
  START ph1, STOP ph2) and reads back 0, another master owns the bus. Both lines are
  released immediately and STATUS.AL is set. This is the multi-master rule of
  UM10204 §3.1.8.
* **BUS_BUSY** follows START and STOP conditions from any master.

## Registers (base 0x2000_6000)
| Offset | Name | Bits |
|---|---|---|
| 0x00 | PRESCALE | [15:0], reset 249 (100 kHz at 100 MHz); write ignored while busy |
| 0x04 | CTRL | [0] EN, [1] IRQ_EN |
| 0x08 | TXDATA | [7:0] |
| 0x0C | CMD | [0] STA, [1] WR, [2] RD, [3] STO, [4] NACK (ignored while busy or disabled) |
| 0x10 | STATUS | [0] BUSY, [1] RXACK (1 = NACK), [2] AL (W1C), [3] DONE (W1C), [4] BUS_BUSY |
| 0x14 | RXDATA | [7:0] |

`irq = IRQ_EN && (DONE || AL)`

## Verification
* **Golden model** (`model/i2c_model.py`): a command-level master, a 24C02-style memory
  target and a bit-level bus decoder.
* **cocotb** (`tb/cocotb/test_i2c.py`): the testbench closes the open-drain loop every
  clock (DUT ∧ bit-level target ∧ rogue master). It runs random programs of writes,
  pointer-set plus repeated-START reads, ACK/NACK, an absent address, and lone START
  and STOP commands. The decoded bus events must equal the golden list one for one,
  and RXDATA, RXACK and the final target memory must equal the golden values.
* Timing is checked: the SCL period equals `4(P+1)+3` and no bit is lost around a
  repeated START or STOP. A second run stretches the clock randomly after every ACK.
* Arbitration loss is checked both at START and in mid-address, followed by a clean
  recovery transaction.
* 3/3 tests pass, with 93 % line + toggle coverage of `i2c.sv`.
