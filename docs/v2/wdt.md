# v2 block B3: windowed watchdog (`rtl/periph/wdt.sv`)

## Why
A product MCU must recover by itself from a hang. v1 had no watchdog, so a stuck
firmware stayed stuck until power was cycled.

## What it catches

![I2C, PWM and watchdog block diagrams](../figures/periph_v2.svg)

| Cause | Trigger | Failure it catches |
|---|---|---|
| 1 TIMEOUT | counter reaches 0 | hang, dead loop, interrupt storm |
| 2 EARLY | correct kick while COUNT > WINDOW (WINDOW_EN) | runaway loop that still contains the kick |
| 3 BADKEY | KICK written with anything but `0xC0FFEE00` | wild pointer write landing on KICK |

* **Early warning.** STATUS.WARN (and irq) is set when the counter passes WARN, so
  firmware can save a crash record before the reset.
* **LOCK.** Once set, CTRL, LOAD, WINDOW and WARN ignore writes. Runaway code therefore
  cannot switch the dog off. Only a bite or a power-on reset clears it.
* **Reset that remembers.** The block is reset only by power-on reset. Its `rst_o`
  (15 clocks) resets the rest of the SoC, so STATUS.CAUSE tells the rebooted firmware
  why it rebooted.
* **Debug halt** freezes the counter. Without it, stopping the core in GDB would
  always end in a watchdog reset.

## Registers (base 0x2000_8000)
| Offset | Name | Bits |
|---|---|---|
| 0x00 | CTRL | [0] EN, [1] IRQ_EN, [2] LOCK, [3] WINDOW_EN (read-only while locked) |
| 0x04 | LOAD | reload value, reset 0xFFFF |
| 0x08 | WINDOW | a kick is allowed only when COUNT ≤ WINDOW |
| 0x0C | WARN | warning threshold |
| 0x10 | KICK | write `0xC0FFEE00`; ignored while disabled |
| 0x14 | COUNT | read-only |
| 0x18 | STATUS | [0] WARN, [2:1] CAUSE; write bit 0 clears WARN, bit 4 clears CAUSE |

* Timeout after enable or a kick: LOAD+1 clocks.
* Priority when several causes coincide in one cycle: TIMEOUT, then BADKEY, then EARLY.

## Verification
* **Golden model** (`model/wdt_model.py`): cycle-exact.
* **cocotb lockstep** (`tb/cocotb/test_wdt.py`): 80 random scenarios, about 20 000
  clocks. They mix good, bad and early kicks, lock attempts, window on/off, debugger
  halt, "hung" firmware that stops kicking, and flag and cause clears. rst_o, irq and
  every read-back value must equal the model on every cycle, and all three bite causes
  must occur.
* **Directed checks:**
  * the timeout happens after exactly LOAD+1 cycles;
  * the reset pulse lasts exactly 15 clocks;
  * CAUSE survives the reset;
  * LOCK holds CTRL;
  * a bad key bites, a too-early kick bites, and a kick inside the window reloads;
  * halt freezes COUNT.
