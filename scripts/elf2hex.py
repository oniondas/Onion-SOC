#!/usr/bin/env python3
"""Convert a flat binary (objcopy -O binary) into a $readmemh word file.
Usage: elf2hex.py in.bin out.hex [min_words]"""
import sys
data = open(sys.argv[1], "rb").read()
data += b"\0" * (-len(data) % 4)
n = max(len(data) // 4, int(sys.argv[3]) if len(sys.argv) > 3 else 0)
data += b"\0" * (n * 4 - len(data))
with open(sys.argv[2], "w") as f:
    for i in range(n):
        f.write(f"{int.from_bytes(data[4*i:4*i+4], 'little'):08x}\n")
