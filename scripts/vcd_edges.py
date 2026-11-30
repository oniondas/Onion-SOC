"""Read a VCD on stdin, print the time of the first rising and the next falling edge of one
1-bit signal (full dotted path, e.g. TOP.soc_top.u_acc.busy_q). Used by wave_screenshot.sh."""
import sys

want = sys.argv[1].split(".")
scope, code, t, rise = [], None, 0, None
for line in sys.stdin:
    tok = line.split()
    if not tok:
        continue
    if code is None:
        if tok[0] == "$scope":
            scope.append(tok[2])
        elif tok[0] == "$upscope":
            scope.pop()
        elif tok[0] == "$var" and scope + [tok[4]] == want:
            code = tok[3]
        continue
    if tok[0][0] == "#":
        t = int(tok[0][1:])
    elif tok[0][1:] == code and tok[0][0] in "01":
        if tok[0][0] == "1" and rise is None:
            rise = t
        elif tok[0][0] == "0" and rise is not None:
            print(rise, t)
            sys.exit(0)
sys.exit("signal not found or no complete pulse")
