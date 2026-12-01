#!/usr/bin/env bash
# Build the browser dev board: firmware -> Verilator C++ -> WebAssembly -> one self-contained HTML file.
# Two chips go into the page: the v2 RTL (this tree) and the v1 RTL (git tag v1.0), each with its own
# firmware build, boot ROM and probe table.
# Needs: riscv64-unknown-elf-gcc, verilator 5.x, emsdk (source emsdk_env.sh first), python3, git.
set -euo pipefail
WEB="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$WEB/.." && pwd)"
B="$WEB/build"; mkdir -p "$B" "$WEB/dist"
V1TAG="${V1TAG:-v1.0}"

# v1 sources: the tagged v1 tree, unmodified
if [ -z "${UI_ONLY:-}" ]; then
  rm -rf "$B/v1src"; mkdir -p "$B/v1src"
  git -C "$ROOT" archive "$V1TAG" rtl sw scripts docs/figures | tar x -C "$B/v1src"
fi

build_chip() {   # build_chip <v1|v2> <rtl tree> <march> <demos...>
  local ver=$1 src=$2 march=$3; shift 3
  local O="$B/$ver"; rm -rf "$O"; mkdir -p "$O/fwfs" "$O/wobj"
  make -s -C "$src/sw/bootrom" >/dev/null
  cp "$src/sw/bootrom/build/bootrom.hex" "$O/fwfs/bootrom.hex"
  make -s -C "$WEB/fw" OUT="$O/fw" VER="${ver#v}" MARCH="$march" COMMON="$src/sw/common" DEMOS="$*" 2>&1 \
    | grep -v "RWX permissions" || true
  # 1. Verilate the unmodified RTL; read-only probes come from probes.txt (public_flat_rd only)
  python3 "$WEB/sim/gen_probes.py" vlt "$ver" "$WEB/sim/probes.txt" "$O/probes.vlt"
  verilator --cc -O3 -sv --top-module soc_top -Wno-fatal --timescale 1ns/1ns -Wno-UNUSEDSIGNAL -Wno-UNUSEDPARAM \
    --x-assign fast --x-initial fast ${NOCG:++define+ONION_NO_CG} -GBOOTROM_FILE='"/fw/bootrom.hex"' --Mdir "$O/vobj" \
    "$src/rtl/lint.vlt" "$O/probes.vlt" $(sed "s#^#$src/#" "$src/rtl/files.f") 2>&1 | grep -E "^%Error" || true
  python3 "$WEB/sim/gen_probes.py" hdr "$ver" "$WEB/sim/probes.txt" "$O/vobj/Vsoc_top___024root.h" "$O/vobj/probes_gen.h"
  # 2. C++ -> wasm (Verilator 5.020 predates wasm: VL_IGNORE_UNKNOWN_ARCH, plus two missing std includes)
  local V; V=$(verilator --getenv VERILATOR_ROOT)/include
  local CF="-O3 -std=c++17 -DVL_IGNORE_UNKNOWN_ARCH -DONION_V2=$([ "$ver" = v2 ] && echo 1 || echo 0) -include cstdint -include type_traits -I $O/vobj -I $V -I $V/vltstd"
  for f in "$O"/vobj/*.cpp "$V/verilated.cpp" "$V/verilated_threads.cpp" "$WEB/sim/board.cpp"; do
    em++ $CF -c "$f" -o "$O/wobj/$(basename "$f" .cpp).o" &
  done; wait
  local EXP
  EXP=$(grep -oE '^[a-z0-9_ *]+\bsim_[a-z0-9_]+\(' "$WEB/sim/board.cpp" | grep -oE 'sim_[a-z0-9_]+' | sort -u \
        | sed 's/^/"_/; s/$/"/' | paste -sd, -)
  em++ -O3 "$O"/wobj/*.o -o "$O/onion_sim.js" -sMODULARIZE=1 -sEXPORT_NAME="OnionSim_$ver" -sSINGLE_FILE=1 \
    -sSINGLE_FILE_BINARY_ENCODE=0 -sALLOW_MEMORY_GROWTH=1 -sINITIAL_MEMORY=64MB -sENVIRONMENT=web,node \
    -sEXPORTED_FUNCTIONS="[$EXP,\"_malloc\",\"_free\"]" \
    -sEXPORTED_RUNTIME_METHODS='["ccall","cwrap","FS","HEAPU8","HEAPU32","UTF8ToString"]' \
    -sFORCE_FILESYSTEM=1 --embed-file "$O/fwfs/bootrom.hex@/fw/bootrom.hex"
}
if [ -z "${UI_ONLY:-}" ]; then   # UI_ONLY=1: reuse the chips from the last build, only re-pack the page
build_chip v2 "$ROOT"       rv32im_zba_zbb_zicsr chaser buttons fir shell v2board
build_chip v1 "$B/v1src"    rv32im_zicsr         chaser buttons fir shell
fi

# 3. Firmware images, symbols and sources -> one HTML file
python3 - "$WEB" "$B" "$WEB/dist/onion-board.html" <<'PY'
import json, subprocess, sys, pathlib
web, b, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3]
fw = {}
for ver, demos in [("v2", ["chaser", "buttons", "fir", "shell", "v2board"]), ("v1", ["chaser", "buttons", "fir", "shell"])]:
    for d in demos:
        for c in [40, 80]:
            p = b / ver / "fw" / f"{d}_{c}"
            nm = subprocess.run(["riscv64-unknown-elf-nm", "-n", f"{p}.elf"], capture_output=True, text=True).stdout
            syms = [[int(a, 16), n] for a, t, n in (l.split() for l in nm.splitlines() if len(l.split()) == 3) if t in "Tt"]
            lines = p.with_suffix(".hex").read_text().split()
            while lines and lines[-1] == "00000000":   # SRAM is cleared at power-on anyway
                lines.pop()
            fw[f"{ver}_{d}_{c}"] = {"hex": "\n".join(lines) + "\n", "syms": syms}
src = {d: (web / "fw" / f"{d}.c").read_text() for d in ["chaser", "buttons", "fir", "shell", "v2board"]}
html = (web / "ui" / "index.template.html").read_text()
for ver in ["v1", "v2"]:
    html = html.replace(f"/*@@SIM_{ver}@@*/", (b / ver / "onion_sim.js").read_text())
def svg(path):                                   # the figure itself, without any XML prologue
    t = path.read_text()
    return t[t.index("<svg"):]
# one figure of the whole chip per version; both are drawn by today's docs/figures/blocks.py (soc_live, soc_live_v1)
fd = web.parent / "docs" / "figures"
figs = {"v2": {"soc_live": svg(fd / "soc_live.svg")}, "v1": {"soc_live": svg(fd / "soc_live_v1.svg")}}
html = html.replace("/*@@FIGS@@*/", "const FIGS = " + json.dumps(figs).replace("</", "<\\/") + ";")
html = html.replace("/*@@FW@@*/", "const FWDATA = " + json.dumps(fw) + ";\nconst FWSRC = " + json.dumps(src) + ";")
open(out, "w").write(html)
print(out, len(html) // 1024, "KB")
PY
