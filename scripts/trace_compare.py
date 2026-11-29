#!/usr/bin/env python3
"""Compare RTL and ISS retirement traces line by line.
Usage: trace_compare.py rtl.trace iss.trace  → exit 0 if identical."""
import sys


def compare(a_path, b_path, context=3, drain=0):
    """drain: RTL may retire up to `drain` extra instructions after the EXIT
    store (pipeline drain while the testbench stops); they are ignored."""
    a = open(a_path).read().split("\n")
    b = open(b_path).read().split("\n")
    a = [x for x in a if x]
    b = [x for x in b if x]
    n = min(len(a), len(b))
    for i in range(n):
        if a[i] != b[i]:
            lines = [f"first mismatch at retired instruction #{i}:"]
            for j in range(max(0, i - context), min(n, i + 2)):
                mark = ">>" if j == i else "  "
                lines.append(f"{mark} rtl: {a[j]}   iss: {b[j]}")
            return False, "\n".join(lines), n
    if len(b) <= len(a) <= len(b) + drain:
        a = a[:len(b)]
    if len(a) != len(b):
        return False, f"length differs: rtl={len(a)} iss={len(b)}", n
    return True, f"{n} instructions identical", n


if __name__ == "__main__":
    ok, msg, _ = compare(sys.argv[1], sys.argv[2])
    print(msg)
    sys.exit(0 if ok else 1)
