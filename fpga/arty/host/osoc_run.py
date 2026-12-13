#!/usr/bin/env python3
"""osoc_run.py — load a program into OnionSoC on the Arty board through the boot ROM's
UART loader and log everything the SoC prints.

  osoc_run.py <prog.bin> [--port /dev/ttyUSB1] [--baud 57600] [--secs 30] [--until TEXT]
              [--bit top.bit] [--log out.log] [--reload]
              [--send TEXT=HEX ...] [--type TEXT=cmd|cmd ...]

  --bit     program the FPGA first (openFPGALoader -b arty, SRAM only); this also
            resets the SoC, so the boot ROM prints "OSOC" and waits for an image
  --reload  send the image again every time "OSOC" appears (the watchdog test in
            v2demo resets the whole SoC, which re-enters the boot ROM)
  --send    when a console line contains TEXT, send the bytes HEX (stands in for a
            test bench's UART sender, e.g. drvtest's "@UART_IRQ_RX 200")
  --type    when a console line contains TEXT, type each command plus CR, one per
            1.5 s (drives an interactive shell such as the FreeRTOS demo's)
  Each --send/--type fires once per load of the image.

Loader protocol (sw/bootrom/boot.S): host sends 'O''S''O''C', length (4 bytes LE),
payload; the ROM stores it at 0x1000_0000, echoes the 32-bit byte sum (LE) and jumps.
Each line of the log is stamped with the host time, which is what lines the console
up with the camera video.
"""
import argparse, struct, subprocess, sys, time
import serial

ap = argparse.ArgumentParser()
ap.add_argument('prog'); ap.add_argument('--port', default='/dev/ttyUSB1')
ap.add_argument('--baud', type=int, default=57600); ap.add_argument('--secs', type=float, default=30)
ap.add_argument('--until'); ap.add_argument('--bit'); ap.add_argument('--log')
ap.add_argument('--reload', action='store_true')
ap.add_argument('--send', action='append', default=[])
ap.add_argument('--type', action='append', default=[])
a = ap.parse_args()

def trig(spec):
    t, _, v = spec.partition('=')
    return t, v
sends = [trig(x) for x in a.send]
types = [trig(x) for x in a.type]
fired = set()
queue = []                      # (due time, bytes) for --type

img = open(a.prog, 'rb').read()
img += b'\0' * (-len(img) % 4)
csum = sum(img) & 0xFFFFFFFF
log = open(a.log, 'w') if a.log else None

def out(s):
    line = time.strftime('%H:%M:%S ') + s
    print(line, flush=True)
    if log: log.write(line + '\n'); log.flush()

ser = serial.Serial(a.port, a.baud, timeout=0.05)
ser.reset_input_buffer()
if a.bit:
    out('programming FPGA: ' + a.bit)
    r = subprocess.run(['openFPGALoader', '-b', 'arty', a.bit], capture_output=True, text=True)
    for l in (r.stdout + r.stderr).splitlines():
        if l.strip(): out('  ' + l.strip())
    if r.returncode: sys.exit('openFPGALoader failed')

def send():
    out('OSOC banner seen: sending %s (%d bytes, sum 0x%08x)' % (a.prog, len(img), csum))
    ser.write(b'OSOC' + struct.pack('<I', len(img)) + img)
    ser.flush()
    echo = ser.read(4)
    t0 = time.time()
    while len(echo) < 4 and time.time() - t0 < 10:
        echo += ser.read(4 - len(echo))
    got = struct.unpack('<I', echo)[0] if len(echo) == 4 else None
    out('boot ROM checksum echo: %s -> %s' % ('0x%08x' % got if got is not None else 'none',
                                              'OK' if got == csum else 'MISMATCH'))
    return got == csum

buf, loads, t0 = b'', 0, time.time()
while time.time() - t0 < a.secs:
    buf += ser.read(256)
    while queue and queue[0][0] <= time.time():
        cmd = queue.pop(0)[1]
        out('host: typing "%s"' % cmd)
        ser.write(cmd.encode() + b'\r'); ser.flush()
    while b'\n' in buf:
        line, buf = buf.split(b'\n', 1)
        txt = line.decode('latin-1').rstrip('\r')
        out('| ' + txt)
        if txt.endswith('OSOC') and (loads == 0 or a.reload):
            loads += 1
            fired.clear(); queue.clear()
            if not send(): sys.exit(2)
        for i, (t, v) in enumerate(sends):
            if t in txt and ('s', i) not in fired:
                fired.add(('s', i))
                data = bytes.fromhex(v)
                out('host: sending %d bytes' % len(data))
                ser.write(data); ser.flush()
        for i, (t, v) in enumerate(types):
            if t in txt and ('t', i) not in fired:
                fired.add(('t', i))
                now = time.time()
                for k, cmd in enumerate(v.split('|')):
                    queue.append((now + 1.0 + 1.5 * k, cmd))
        if a.until and a.until in txt:
            t0 = -1e9
if buf: out('| ' + buf.decode('latin-1'))
out('done, %d load(s)' % loads)
