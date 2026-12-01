# GDB session against the simulated SoC (scripts/debug_test.py --gdb runs it)
set pagination off
set confirm off
target extended-remote :3333
info registers pc s2 s3
p/x *(unsigned *)&counter
stepi
info registers pc
break marker
set $pc = (long)&marker
continue
info registers pc
delete
set var *(unsigned *)&mirror = 0x1234abcd
p/x *(unsigned *)&mirror
p/x $misa
detach
