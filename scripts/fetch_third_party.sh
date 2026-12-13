#!/usr/bin/env bash
# Fetch third-party *test and benchmark* sources at pinned commits.
# None of these are part of the SoC RTL; they are only used as test vectors
# (riscv-tests) and benchmark programs (CoreMark). Licenses: BSD-3 / Apache-2.0.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p third_party
if [ ! -d third_party/riscv-tests ]; then
  git clone -q https://github.com/riscv-software-src/riscv-tests.git third_party/riscv-tests
  git -C third_party/riscv-tests checkout -q fbf2e99730936310d54ed356467d2178d05d3328
  git -C third_party/riscv-tests submodule update -q --init env
fi
if [ ! -d third_party/coremark ]; then
  git clone -q https://github.com/eembc/coremark.git third_party/coremark
  git -C third_party/coremark checkout -q 1f483d5b8316753a742cbf5590caf5bd0a4e4777
fi
# Sky130 HD standard-cell liberty (TT, 25 C, 1.8 V) for syn/synth_sky130_core.ys,
# taken from OpenROAD-flow-scripts' platform directory (Apache-2.0).
if [ ! -f syn/pdk/sky130_fd_sc_hd__tt_025C_1v80.lib ]; then
  mkdir -p syn/pdk
  curl -sSfL -o syn/pdk/sky130_fd_sc_hd__tt_025C_1v80.lib \
    https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD-flow-scripts/8ba54e723175036fbe1a3541c7a1141cfc4f83b9/flow/platforms/sky130hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib
fi
# FreeRTOS kernel (MIT) for the RTOS firmware (sw/rtos, sw/rtosdemo, sw/rtosbench).
# Only the portable kernel is used; the OnionSoC port is sw/rtos/port.
if [ ! -d third_party/freertos-kernel ]; then
  git clone -q https://github.com/FreeRTOS/FreeRTOS-Kernel.git third_party/freertos-kernel
  git -C third_party/freertos-kernel checkout -q 4403197721d5b8eb997866dc4a905485a585e184   # V11.3.3
fi
