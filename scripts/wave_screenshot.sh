#!/usr/bin/env bash
# Render GTKWave screenshots of a demo waveform (headless, via Xvfb).
#   scripts/wave_screenshot.sh <wave.fst> <out_dir>
# Writes <out_dir>/gtkwave_full.png (whole run) and gtkwave_accel.png (zoom on the FIR job).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FST="$(realpath "$1")"; OUT="$(realpath "$2")"
for t in gtkwave Xvfb import fst2vcd; do
  command -v "$t" >/dev/null || { echo "screenshot needs $t (apt install gtkwave xvfb imagemagick)"; exit 2; }
done
# first accelerator job: busy_q rising and falling edge (ns)
read -r T0 T1 < <(fst2vcd "$FST" 2>/dev/null | python3 -I "$ROOT/scripts/vcd_edges.py" TOP.soc_top.u_acc.busy_q)
TMP="$(mktemp -d)"
trap 'kill $XPID 2>/dev/null || true; rm -rf "$TMP"' EXIT
Xvfb :87 -screen 0 1800x1000x24 >/dev/null 2>&1 & XPID=$!
sleep 1
shot() {  # $1 = tcl zoom command, $2 = output png
  echo "$1" > "$TMP/z.tcl"
  DISPLAY=:87 gtkwave -S "$TMP/z.tcl" "$FST" "$ROOT/tb/verilator/demo.gtkw" >/dev/null 2>&1 & local G=$!
  sleep 6
  DISPLAY=:87 import -window root "$TMP/raw.png"
  kill $G 2>/dev/null || true; wait $G 2>/dev/null || true
  convert "$TMP/raw.png" -crop 1520x700+280+90 +repage "$2"   # drop the hierarchy pane
  echo "wrote $2"
}
shot "gtkwave::/Time/Zoom/Zoom_Full" "$OUT/gtkwave_full.png"
shot "gtkwave::setZoomRangeTimes $((T0 - 3000)) $((T1 + 3000))" "$OUT/gtkwave_accel.png"
