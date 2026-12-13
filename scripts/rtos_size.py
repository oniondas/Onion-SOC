#!/usr/bin/env python3
"""Code and RAM size of an OnionSoC FreeRTOS image, split by component.

Usage: scripts/rtos_size.py sw/rtosdemo [debug|release]

Each source file of the image is compiled on its own (same flags as the
Makefile) to learn which symbols it defines; the symbols of the linked ELF
(after --gc-sections) are then charged to their component:
  kernel    FreeRTOS tasks.c, queue.c, list.c, heap_4.c (excluding the heap array)
  port      sw/rtos/port + rtos_hooks.c          rtos_drv   sw/rtos/rtos_drv.c
  drivers   sw/drivers                           libc/crt0  sw/common
  app       the firmware's main.c                libgcc     everything else
RAM columns: data+bss, with the heap array and the interrupt stack shown apart.
"""
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fw = os.path.join(ROOT, sys.argv[1] if len(sys.argv) > 1 else "sw/rtosdemo")
mode = sys.argv[2] if len(sys.argv) > 2 else "release"
name = os.path.basename(fw.rstrip("/"))
bdir = "build-rel" if mode == "release" else "build"
elf = os.path.join(fw, bdir, name + ".elf")
subprocess.run(["make", "-s", "-C", fw, "release" if mode == "release" else "all"], check=True,
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

K = os.path.join(ROOT, "third_party/freertos-kernel")
groups = {
    "kernel": [f"{K}/tasks.c", f"{K}/queue.c", f"{K}/list.c", f"{K}/portable/MemMang/heap_4.c"],
    "port": [f"{ROOT}/sw/rtos/port/port.c", f"{ROOT}/sw/rtos/port/portasm.S", f"{ROOT}/sw/rtos/rtos_hooks.c"],
    "rtos_drv": [f"{ROOT}/sw/rtos/rtos_drv.c"],
    "drivers": sorted(f"{ROOT}/sw/drivers/{f}" for f in os.listdir(f"{ROOT}/sw/drivers") if f.endswith((".c", ".S"))),
    "libc/crt0": [f"{ROOT}/sw/common/lib.c", f"{ROOT}/sw/common/crt0.S"],
    "app": [os.path.join(fw, "main.c")],
}
flags = ["-march=rv32im_zba_zbb_zicsr_zifencei", "-mabi=ilp32", "-O2", "-ffunction-sections", "-fdata-sections",
         "-ffreestanding", "-I" + f"{ROOT}/sw/common", "-I" + f"{ROOT}/sw/drivers", "-I" + f"{ROOT}/sw/rtos",
         "-I" + f"{ROOT}/sw/rtos/port", "-I" + f"{ROOT}/sw/rtos/include", "-I" + f"{K}/include", "-DCONSOLE_SIM"]
if mode == "release":
    flags.append("-DRTOS_RELEASE")

owner = {}
with tempfile.TemporaryDirectory() as td:
    for g, files in groups.items():
        for f in files:
            o = os.path.join(td, "x.o")
            subprocess.run(["riscv64-unknown-elf-gcc", *flags, "-c", f, "-o", o], check=True)
            for line in subprocess.run(["riscv64-unknown-elf-nm", o], capture_output=True, text=True).stdout.splitlines():
                p = line.split()
                if len(p) == 3 and p[1] not in "Uw":
                    owner.setdefault(p[2], g)

rows = {g: [0, 0] for g in list(groups) + ["libgcc"]}
special = {"ucHeap": "heap", "isr_stack": "isr stack"}
extra = {}
for line in subprocess.run(["riscv64-unknown-elf-nm", "-S", elf], capture_output=True, text=True).stdout.splitlines():
    p = line.split()
    if len(p) != 4:
        continue
    size, typ, sym = int(p[1], 16), p[2], re.sub(r"\.(part|constprop|isra)\.\d+$", "", p[3])
    if sym in special:
        extra[special[sym]] = size
        continue
    g = owner.get(sym, "libgcc")
    rows[g][0 if typ in "TtRr" else 1] += size

tot_t = sum(r[0] for r in rows.values())
tot_r = sum(r[1] for r in rows.values())
print(f"{name} ({mode}): code+rodata and static RAM by component (bytes)")
print(f"{'component':12s} {'code':>7s} {'RAM':>7s}")
for g, (t, r) in rows.items():
    print(f"{g:12s} {t:7d} {r:7d}")
sz0 = subprocess.run(["riscv64-unknown-elf-size", elf], capture_output=True, text=True).stdout.splitlines()[1].split()
print(f"{'strings etc':12s} {int(sz0[0]) - tot_t:7d} {'':7s}   (string literals have no symbol)")
print(f"{'total':12s} {int(sz0[0]):7d} {tot_r:7d}")
for k, v in extra.items():
    print(f"{k:12s} {'':7s} {v:7d}")
sz = subprocess.run(["riscv64-unknown-elf-size", elf], capture_output=True, text=True).stdout.splitlines()[1].split()
print(f"ELF: text {sz[0]}  data {sz[1]}  bss {sz[2]}   (SRAM 65536; the rest is the start-up stack)")
