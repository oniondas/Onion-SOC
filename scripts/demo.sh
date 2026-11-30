#!/usr/bin/env bash
# One-command demo of OnionSoC v1 in simulation (no FPGA needed).
#
#   scripts/demo.sh            build everything, run the demo firmware, write the waveform
#   SCREENSHOT=1 scripts/demo.sh   also render GTKWave screenshots (needs gtkwave + Xvfb)
#
# What you see:
#   * the UART console of the chip (decoded by the testbench at the TX pin)
#   * the accelerator vs software FIR and dot product, with cycle counts and the speed-up
#   * timer, software and accelerator interrupts, SPI loop-back, GPIO loop-back
#   * an 8-LED chaser on gpio_o[7:0], drawn by the testbench as ○○●○○○○○
#   * build/demo/onion_demo.fst: every signal in the SoC, for GTKWave or Surfer
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/build/demo"
mkdir -p "$OUT"
cd "$ROOT"

for t in verilator riscv64-unknown-elf-gcc python3 make; do
  command -v "$t" >/dev/null || { echo "missing tool: $t (see README, Quick start)"; exit 2; }
done

echo "== building boot ROM, demo firmware and the Verilator model (with waveform tracing)"
make -s -C sw/bootrom >/dev/null
make -s -C sw/demo >/dev/null
make -s -C tb/verilator TRACE=1 >/dev/null

echo "== running the SoC: everything below is printed by the chip's own UART"
echo
set +e
tb/verilator/obj_dir_trace1/Vsoc_top +sram=sw/demo/build/demo.hex +uart_div=4 +leds \
    +wave +wave_file="$OUT/onion_demo.fst" | tee "$OUT/console.txt"
rc=${PIPESTATUS[0]}
set -e

echo
echo "== console log : $OUT/console.txt"
echo "== waveform    : $OUT/onion_demo.fst  (every signal, 1 cycle = 10 ns at 100 MHz)"
echo "   open with   : gtkwave $OUT/onion_demo.fst tb/verilator/demo.gtkw"
echo "            or : surfer $OUT/onion_demo.fst"
if [ -n "${SCREENSHOT:-}" ]; then
  scripts/wave_screenshot.sh "$OUT/onion_demo.fst" "$OUT"
fi
[ $rc -eq 0 ] && echo "== RESULT: DEMO PASSED" || echo "== RESULT: DEMO FAILED (exit $rc)"
exit $rc
