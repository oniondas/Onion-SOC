#!/usr/bin/env bash
# Build the browser dev board: firmware -> Verilator C++ -> WebAssembly -> one self-contained HTML file.
# Needs: riscv64-unknown-elf-gcc, verilator 5.x, emsdk (source emsdk_env.sh first), python3.
set -euo pipefail
WEB="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$WEB/.." && pwd)"
B="$WEB/build"; mkdir -p "$B" "$WEB/dist"
make -s -C "$ROOT/sw/bootrom" >/dev/null
make -s -C "$WEB/fw" 2>&1 | grep -v "RWX permissions" || true
# 1. Verilate the unmodified RTL (display probes via probes.vlt only)
rm -rf "$B/vobj"
verilator --cc -O3 -sv --top-module soc_top -Wno-fatal --timescale 1ns/1ns -Wno-UNUSEDSIGNAL -Wno-UNUSEDPARAM \
  --x-assign fast --x-initial fast ${NOCG:++define+ONION_NO_CG} -GBOOTROM_FILE='"/fw/bootrom.hex"' --Mdir "$B/vobj" \
  "$ROOT/rtl/lint.vlt" "$WEB/sim/probes.vlt" $(sed "s#^#$ROOT/#" "$ROOT/rtl/files.f") 2>&1 | grep -E "^%Error" || true
# 2. C++ -> wasm (Verilator 5.020 predates wasm: VL_IGNORE_UNKNOWN_ARCH, plus two missing std includes)
V=$(verilator --getenv VERILATOR_ROOT)/include
CF="-O3 -std=c++17 -DVL_IGNORE_UNKNOWN_ARCH -include cstdint -include type_traits -I $B/vobj -I $V -I $V/vltstd"
rm -rf "$B/wobj"; mkdir -p "$B/wobj" "$B/fwfs"
for f in "$B"/vobj/*.cpp "$V/verilated.cpp" "$V/verilated_threads.cpp" "$WEB/sim/board.cpp"; do
  em++ $CF -c "$f" -o "$B/wobj/$(basename "$f" .cpp).o" &
done; wait
cp "$ROOT/sw/bootrom/build/bootrom.hex" "$B/fwfs/bootrom.hex"
EXP='["_sim_load","_sim_run","_sim_set_inputs","_sim_uart_send","_sim_cycle","_sim_gpio_o","_sim_exited","_sim_exit_code","_sim_framing_errors","_sim_dac","_sim_last_pc","_sim_last_instr","_sim_trace_ptr","_sim_trace_len","_sim_instret","_sim_uart_take","_sim_uart_take_len","_sim_ev_ptr","_sim_ev_len","_sim_dac_ptr","_sim_dac_len","_sim_ev_overflow","_sim_ev_clear","_sim_pwm_duty","_sim_eeprom_ptr","_sim_eeprom_writes","_sim_eeprom_reads","_sim_chip_resets","_sim_wdt_count","_sim_wdt_load","_sim_wdt_en","_malloc","_free"]'
em++ -O3 "$B"/wobj/*.o -o "$B/onion_sim.js" -sMODULARIZE=1 -sEXPORT_NAME=OnionSim -sSINGLE_FILE=1 \
  -sSINGLE_FILE_BINARY_ENCODE=0 -sALLOW_MEMORY_GROWTH=1 -sINITIAL_MEMORY=64MB -sENVIRONMENT=web,node \
  -sEXPORTED_FUNCTIONS="$EXP" -sEXPORTED_RUNTIME_METHODS='["ccall","cwrap","FS","HEAPU8","HEAPU32","UTF8ToString"]' \
  -sFORCE_FILESYSTEM=1 --embed-file "$B/fwfs/bootrom.hex@/fw/bootrom.hex"
# 3. Firmware images, symbols and sources -> one HTML file
python3 - "$WEB" "$B/onion_sim.js" "$WEB/dist/onion-board.html" <<'PY'
import json, subprocess, sys, pathlib
web, simjs, out = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
fw = {}
for d in ["chaser", "buttons", "fir", "shell", "v2board"]:
    for c in [40, 80]:
        b = web / "fw" / "build" / f"{d}_{c}"
        nm = subprocess.run(["riscv64-unknown-elf-nm", "-n", f"{b}.elf"], capture_output=True, text=True).stdout
        syms = [[int(a, 16), n] for a, t, n in (l.split() for l in nm.splitlines() if len(l.split()) == 3) if t in "Tt"]
        hexs = (b.with_suffix(".hex")).read_text()
        # trim trailing zero words (SRAM is cleared at power-on anyway)
        lines = hexs.split(); 
        while lines and lines[-1] == "00000000": lines.pop()
        fw[f"{d}_{c}"] = {"hex": "\n".join(lines) + "\n", "syms": syms, "src": (web / "fw" / f"{d}.c").read_text()}
html = (web / "ui" / "index.template.html").read_text()
html = html.replace("/*@@SIM@@*/", open(simjs).read()).replace("/*@@FW@@*/", "const FWDATA = " + json.dumps(fw) + ";")
open(out, "w").write(html)
print(out, len(html) // 1024, "KB")
PY
