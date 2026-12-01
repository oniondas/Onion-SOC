# v2 block B2: PWM timer (`rtl/periph/pwm.sv`)

## Why
v1's only timer was the RISC-V `mtime` compare. Generating PWM for an LED, a servo or
a motor meant toggling GPIO from an interrupt, which jitters by the interrupt latency
and burns CPU. A hardware PWM timer is standard on every MCU. Complementary outputs
with dead time are what a half-bridge needs, and they are a common interview topic
for power and motor-control roles.

## Design

![I2C, PWM and watchdog block diagrams](../figures/periph_v2.svg)

* **One 16-bit counter**, stepped every `PRESC+1` clocks.
  * Edge-aligned mode: 0…TOP, so period = TOP+1 ticks and duty = CMP/(TOP+1).
  * Center-aligned mode: 0…TOP…1, so period = 2·TOP ticks.
* **Four compare channels.** The reference is `count < CMP` while counting up and
  `count ≤ CMP` while counting down.
  * Why the down compare differs: the center-aligned sequence visits 0 and TOP only
    once, on the way up. With the +1 on the way down, each half has exactly CMP high
    ticks, so duty = CMP/TOP and the pulse is symmetric about count = 0.
  * Edge cases: CMP = 0 is always low; CMP > TOP is always high.
* **Double-buffered TOP/CMP.** Writes go to a buffer, which is copied to the active
  register at the PERIOD event (count back to 0). While the timer is disabled the copy
  happens continuously. A duty change therefore never produces a runt pulse or a
  double pulse.
* **Dead time** (COMP_EN). Whenever the reference changes, both pins of the channel
  go inactive for DEADTIME clocks, then the new side turns on.
  * The high and low pins are never active together, so the two switches of a
    half-bridge never conduct at once (no shoot-through).
  * A pulse shorter than the dead time is swallowed, as in commercial timers.
* **POL** inverts both pins, for active-low gate drivers.

## Registers (base 0x2000_7000)
| Offset | Name | Bits |
|---|---|---|
| 0x00 | CTRL | [0] EN, [1] CENTER, [2] IRQ_EN |
| 0x04 | PRESC | [15:0] |
| 0x08 | TOP | [15:0], buffered, reset 0xFFFF |
| 0x0C | COUNT | [15:0], write loads |
| 0x10 | STATUS | [0] PERIOD (W1C), [1] counting up |
| 0x14 | DEADTIME | [7:0] clocks |
| 0x18 | CHCTRL | per channel i, bits 4i+: [0] EN, [1] POL, [2] COMP_EN |
| 0x20–0x2C | CMP0–3 | [15:0], buffered |

## Verification
* **Golden model** (`model/pwm_model.py`): cycle-exact. It mirrors every register and
  is stepped with the same register write as the RTL on each clock.
* **cocotb lockstep** (`tb/cocotb/test_pwm.py`): 40 random scenarios, about 12 500
  clocks in total. Random buffered TOP/CMP changes, COUNT writes, enable and polarity
  changes and flag clears are issued at random cycles. pwm_o, pwm_n_o, irq and every
  read-back value must equal the model on every cycle.
* Independent property checks on the RTL:
  * no shoot-through on any complementary channel;
  * measured duty equals the formula, in both modes;
  * every dead-time gap equals DEADTIME.
* A register walk (all-ones, alternating and all-zeros patterns, counter run near 0xFFFF) toggles every stored bit in lockstep with the model.
* Mutation check: adding one clock to the model's dead time makes both tests fail at
  the first affected cycle.
