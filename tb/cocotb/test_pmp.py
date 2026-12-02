"""PMP checker (rtl/core/pmp.sv) vs. model/iss.py:pmp_check.
Random configurations biased towards the interesting cases (overlapping
entries, TOR chains, NAPOT sizes from 8 B to the whole space, locked entries),
and addresses drawn near region boundaries, for both privileges and all three
access types. 30 000 checks."""
import random
import cocotb
from cocotb.triggers import Timer
from iss import pmp_check, NPMP


def rand_cfg(rng):
    cfg, addr = [], []
    base = rng.choice([0x1000_0000, 0x2000_0000, 0x0000_0000, rng.getrandbits(32) & ~0xFFF])
    for _ in range(NPMP):
        a = rng.choice([0, 1, 1, 2, 3, 3])
        c = (a << 3) | rng.getrandbits(3) | (0x80 if rng.random() < 0.2 else 0)
        if not c & 1:
            c &= ~2                             # legal combinations only, as csr.sv stores them
        k = rng.randrange(0, 32)
        if a == 3:
            y = ((base >> 2) & ~((1 << (k + 1)) - 1)) | ((1 << k) - 1)
        else:
            y = ((base >> 2) + rng.randrange(-64, 4096)) & 0xFFFF_FFFF
        if rng.random() < 0.05:
            y = 0xFFFF_FFFF
        cfg.append(c)
        addr.append(y & 0xFFFF_FFFF)
    return cfg, addr


@cocotb.test()
async def random_configs(dut):
    rng = random.Random(22)
    n = 0
    for _ in range(600):
        cfg, addr_r = rand_cfg(rng)
        dut.cfg.value = sum(c << (8 * i) for i, c in enumerate(cfg))
        dut.addr_r.value = sum(y << (32 * i) for i, y in enumerate(addr_r))
        pts = [rng.getrandbits(32)] + [((y << 2) + d) & 0xFFFF_FFFC for y in addr_r for d in (-4, 0, 4)]
        for _ in range(50):
            a = rng.choice(pts) & ~3
            priv_m = rng.getrandbits(1)
            acc = rng.choice([1, 2, 4])
            dut.addr.value, dut.priv_m.value, dut.acc.value = a, priv_m, acc
            await Timer(1, "ns")
            exp = pmp_check(cfg, addr_r, a, priv_m, acc)
            got = int(dut.ok.value)
            assert got == exp, f"cfg={[hex(c) for c in cfg]} addr={[hex(y) for y in addr_r]} " \
                               f"a={a:#x} m={priv_m} acc={acc}: rtl={got} model={exp}"
            n += 1
    dut._log.info(f"{n} checks")
