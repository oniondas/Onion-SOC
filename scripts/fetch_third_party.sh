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
