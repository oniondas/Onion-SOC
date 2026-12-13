# OnionSoC v2.1 on a real FPGA: Digilent Arty A7-35T

The full SoC (`rtl/top/soc_top.sv`, unchanged) runs on a Digilent Arty A7-35T
(XC7A35T-1CSG324), built only with open-source tools: Yosys, nextpnr-xilinx
(openXC7) and the Project X-Ray bitstream database. Vivado is not used anywhere.

The board is a public remote board at [fpgas.online](https://ps1.fpgas.online/fpgas/)
(Chicago): an Arty wired to a Raspberry Pi, reached over SSH, with a camera on the LEDs.
The Pi programs the FPGA over JTAG (`openFPGALoader`) and talks to the SoC through the
Arty's USB serial port.

## Results (measured on the board, 2 Dec 2026)

The same RTL built with AMD Vivado instead runs on this board at 62.5 MHz (212 CoreMark) with
29 % fewer LUTs: see [`../vivado/`](../vivado/README.md) for the side-by-side comparison.

| | |
|---|---|
| Clock | **33.33 MHz** (PLL: 100 MHz × 10 / 30) |
| Static timing (nextpnr-xilinx) | Fmax 34.72 MHz, **PASS** at 33.33 MHz (placement seed 4) |
| Critical path | 28.8 ns = 7.1 ns logic + 21.7 ns routing |
| LUTs (nextpnr, slice LUT sites) | 17 477 / 20 800 (84 %) |
| Logic LUTs (Yosys, LUT2..LUT6) | 13 379, plus 140 LUT-RAM cells (64 RAM32M, 72 RAM64M, 4 RAM128X1D) |
| Flip-flops | 4 606 / 41 600 (11 %) |
| Block RAM | 21 RAMB36 + 2 RAMB18 (of 50 RAMB36) |
| DSP48E1 | 4 / 90 |
| **CoreMark** | **3.390 CoreMark/MHz**, "Correct operation validated" ([log](results/coremark.log)) |
| CoreMark cycles | 11 799 112 cycles, 10 630 099 instructions, CPI 1.109 (40 iterations) |

The CoreMark result is bit-for-bit what the Verilator model of the same RTL reports
(3.390, same cycle count). That is expected: the design is synchronous and the clock is
slow enough to meet timing, so hardware and RTL must agree cycle by cycle. In absolute
terms 3.390 CoreMark/MHz × 33.33 MHz = **113 CoreMark** on this board.

CoreMark prints "Total time (secs): 11" because `core_portme.c` counts one "second" per
million cycles (so the 10-second validity rule can be met in simulation). The real run
takes 0.35 s.

### Camera

![LD0 colours on the board camera](results/leds_camera.jpg)

The site's camera sees the RGB LED LD0 well (and the LD1 heartbeat next to it), so
`sw/fpga/ledshow` first sets eight colours on LD0, 2 s each, printing each colour on the UART
just before setting it ([log](results/ledshow.log)). The frames above come from the camera's
live stream. The clock in the corner is the Pi's own clock, burned in by its camera pipeline,
and the caption is the UART line the SoC printed for that colour. The camera image runs about
2 s behind the UART, its encoder and stream latency, so the captions are shown 2 s after their
UART time stamps. Then the chaser runs (700 ms per step) with "all LEDs on/off" every fourth
sweep.

### Demo programs

| Program | Result on the board |
|---|---|
| `sw/demo` (v1 demo) | 9 of 10 checks pass: RV32IM `misa`, FIR on the MAC accelerator bit-exact (7.39× end-to-end, 54× engine), dot product, 3 kinds of interrupt, SPI and GPIO loop-backs ([log](results/demo_v1.log)) |
| `sw/v2demo` | 15 of 18 checks pass: watchdog timeout and bad-key resets (the SoC really resets, the boot ROM reloads the program, the reset cause survives), PWM, DMA copies, DMA-fed FIR (30.25× with scratchpad + packed DMA), DMA bus error ([log](results/v2demo.log)) |

The failures (4 checks, 3 causes), stated plainly:

1. **I2C EEPROM (2 checks).** The demo expects a 24C02 EEPROM at address 0x50, which the
   Verilator testbench models. The Arty has no I2C device, so the page write is NACKed.
   The two I2C checks that need no device pass (absent address NACKed, bus idle after STOP).
2. **WFI does not wait on the FPGA build (`sw/demo`).** With `ONION_NO_CG` the core clock gate
   in `core.sv` becomes a wire (`clk_gate.sv`), and the core's flops have no enable that
   stands in for it, so after WFI the core keeps running (mtime +12 instead of ≥ 2 900).
   The RISC-V privileged spec allows WFI to be a no-op, so software stays correct (the DMA
   test that sleeps on WFI still wakes on its interrupt and passes), but the demo expects
   a real wait. Fix for a later version: under `ONION_NO_CG`, hold the core pipeline while
   `sleep_q` is set (or use a BUFGCE).
3. **"core clock gated during the transfer" (`sw/v2demo`).** Same cause: the FPGA build
   has no clock gating, so the core counts every cycle. This check only makes sense on the
   clock-gated (simulation/ASIC) build.

The loader itself glitched twice in about 20 loads: once it read text instead of the checksum
echo, and once it saw no banner, both right after reprogramming while the previous program
was still printing. Both reruns passed, and three back-to-back v2demo runs then passed the same
way (logs above are from the final bitstream).

One firmware change came from the board: `sw/v2demo` armed the watchdog with a
20 000-cycle timeout and then printed a line. With the simulator's fast UART that works;
at 38 400 baud the line takes ~350 000 cycles and the watchdog fired mid-line. The demo now
waits for the UART to drain before arming, and the timeout is a build option
(`WDT_CYCLES`, 2 000 000 on the board, 20 000 by default).

### 50 MHz

A 50 MHz build (`PLL_DIV=20`) also ran a test program correctly on this board, but
nextpnr's static timing says the design closes only at about 34 MHz, so 50 MHz is outside the
signed-off margin and is not claimed. Fmax also depends on the placement seed: seeds 1 to 4
gave 34.1, 30.8, 33.5 and 34.7 MHz, and `build.sh` uses seed 4. The critical path is 76 % routing: at 84 % LUT use the placement
is congested. Getting faster means getting smaller (Yosys maps this design to more LUTs than
a commercial flow would) or a larger part (Arty A7-100T).

## Board wiring (`arty_top.sv`, `arty.xdc`)

```
100 MHz (E3) ─► PLLE2_BASE (VCO 1000 MHz) ─► BUFG ─► clk = 1000 / PLL_DIV MHz
reset         = PLL locked AND reset button (C2) AND 65 536-cycle power-on delay
UART          FTDI USB serial: A9 → SoC rx, SoC tx → D10   (38 400 baud at 33.33 MHz)
gpio_i[0]     = 1: boot ROM waits for a program on the UART (no rebuild per program)
gpio_i[31:1]  = rotl(gpio_o, 8): same loop-back as the Verilator testbench
SPI           MOSI looped to MISO; I2C lines pulled up (no device)
LEDs          LD4..LD7 = gpio_o[3:0], LD0..LD3 green = gpio_o[7:4]
              LD0 red / blue = gpio_o[8] / gpio_o[9] (any colour on LD0 from firmware)
              LD1 blue = heartbeat (clk / 2^25), LD3 blue/red = program exited pass/fail
```

The boot ROM's UART starts at BAUDDIV 867, so the baud rate is f_clk / 868:
33.33 MHz / 868 = 38 402 baud (0.005 % from 38 400). Programs are built with
`UART_DIV=867` so they keep the same rate.

## Build

```sh
# tools: oss-cad-suite (yosys), openXC7 (nextpnr-xilinx, fasm2frames, xc7frames2bit,
#        chipdb-xc7a50t.bin, prjxray-db), riscv64-unknown-elf-gcc
export CHIPDB=.../chipdb-xc7a50t.bin PRJXRAY_DB=.../prjxray-db
PLL_DIV=30 fpga/arty/build.sh          # -> fpga/arty/build/div30_s4/onion_arty_div30_s4.bit (~5 min)

make -C sw/demo UART_DIV=867
make -C sw/bench/coremark UART_DIV=867
make -C sw/v2demo UART_DIV=867 EXTRA=-DWDT_CYCLES=2000000
make -C sw/fpga/ledshow CLK_HZ=33333333 STEP_MS=700
```

The xc7a35t uses the xc7a50t chip database: it is the same die, and the part name
(`xc7a35tcsg324-1`) sets the IDCODE written into the bitstream.

## Run (on the Pi that has the board)

```sh
python3 fpga/arty/host/osoc_run.py coremark.bin --bit onion_arty_div30.bit --baud 38400 --secs 60
python3 fpga/arty/host/osoc_run.py v2demo.bin   --bit onion_arty_div30.bit --baud 38400 --reload --secs 45
```

`osoc_run.py` programs the FPGA (which resets the SoC), waits for the boot ROM's `OSOC`
banner, sends the program with the loader header (`OSOC`, length, payload), checks the
checksum the ROM echoes and logs every line with the host time. `--reload` sends the
program again each time the SoC resets itself (the watchdog tests). `--send TEXT=HEX`
sends bytes when a console line contains `TEXT` (the board build of `sw/drvtest` uses it
in place of the simulation bench's UART sender), and `--type TEXT=cmd|cmd` types commands
into an interactive shell, one every 1.5 s (the FreeRTOS demo). See
[docs/drivers/BOARD.md](../../docs/drivers/BOARD.md).

`sw/fpga/ledshow` is a slow LED chaser (150 ms per step, timed with `mcycle`) for the
board camera. Each sweep prints its cycle count, and the host time stamps between sweeps
(14 steps = 2.1 s) confirm that the clock really runs at the frequency the PLL is set to.
