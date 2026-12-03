"""CLIC (rtl/periph/clic.sv): register map, pending rules and arbitration vs. a
Python model.
  * random_arbitration: random mnlbits / ctl / enable / pending patterns; the
    registered winner (id, level, shv) must be the largest {ctl, id} among the
    enabled pending interrupts, with the level built from the top mnlbits of ctl
  * pending_rules: level-triggered ip follows src XOR polarity and ignores
    writes; edge-triggered ip is set on the chosen edge only, and by software
  * ack: an ack clears an edge-triggered pending bit and masks irq_valid for the
    following cycle, so the core never sees the acknowledged id twice"""
import random
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly
from common import start, RegBus

NINT = 32


def int_addr(i):
    return 0x1000 + 4 * i


def level_of(ctl3, nlbits):
    ctl8 = (ctl3 << 5) | 0x1F
    lmask = (~(0xFF >> nlbits)) & 0xFF
    return ((ctl8 & lmask) | (~lmask & 0xFF)) & 0xFF


def model_winner(ip, ie, ctl):
    best = None
    for i in range(NINT):
        if ip[i] and ie[i]:
            key = (ctl[i], i)
            if best is None or key > best:
                best = key
    return best


async def idle(dut):
    dut.src.value = 0
    dut.ack.value = 0
    dut.ack_id.value = 0
    await start(dut)
    return RegBus(dut)


@cocotb.test()
async def random_arbitration(dut):
    bus = await idle(dut)
    rng = random.Random(2202)
    assert await bus.read(0x0004) == (3 << 21) | (0x09 << 13) | NINT
    ctl, ie, shv, ip = [0] * NINT, [0] * NINT, [0] * NINT, [0] * NINT
    for rnd in range(150):
        nlbits = rng.randint(0, 15)
        await bus.write(0x0000, nlbits)
        nl = min(nlbits, 8)
        assert await bus.read(0x0000) == nl
        # sparse patterns make ties and single winners common
        density = rng.choice([0.05, 0.2, 0.5, 0.9])
        for i in range(NINT):
            ctl[i] = rng.choice([0, 0, 1, 3, 5, 7]) if rng.random() < 0.7 else rng.randint(0, 7)
            ie[i] = int(rng.random() < 0.7)
            shv[i] = rng.getrandbits(1)
            ip[i] = int(rng.random() < density)
            # attr first (edge-triggered: software pending, shv), then ip/ie/ctl:
            # the ip byte only takes writes once the interrupt is edge-triggered
            attr = (1 << 17) | (shv[i] << 16)
            await bus.write(int_addr(i), attr, 0x4)
            await bus.write(int_addr(i), (ctl[i] << 29) | attr | (ie[i] << 8) | ip[i])
        await RisingEdge(dut.clk)
        await RisingEdge(dut.clk)
        await ReadOnly()
        w = model_winner(ip, ie, ctl)
        assert int(dut.irq_valid.value) == int(w is not None), f"round {rnd}"
        if w is not None:
            c, i = w
            assert int(dut.irq_id.value) == i, f"round {rnd}: id {int(dut.irq_id.value)} != {i}"
            assert int(dut.irq_level.value) == level_of(c, nl)
            assert int(dut.irq_shv.value) == shv[i]
        await RisingEdge(dut.clk)
        # read-back of one random interrupt word
        k = rng.randrange(NINT)
        v = await bus.read(int_addr(k))
        assert v == (ctl[k] << 29) | (0x1F << 24) | (0b11 << 22) | (1 << 17) | (shv[k] << 16) | \
            (ie[k] << 8) | ip[k]


@cocotb.test()
async def pending_rules(dut):
    bus = await idle(dut)
    rng = random.Random(77)
    # attr per id: bit0 edge, bit1 neg
    mode = [rng.randint(0, 3) for _ in range(NINT)]
    for i in range(NINT):
        await bus.write(int_addr(i), ((mode[i] & 1) << 17) | ((mode[i] >> 1) << 18), 0x4)
    src_prev = 0
    ip = [0] * NINT
    dut.src.value = 0
    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    # bring the model in line with reset: level ids with neg pend immediately
    for i in range(NINT):
        if not mode[i] & 1:
            ip[i] = (mode[i] >> 1) & 1
    for step in range(300):
        src = rng.getrandbits(NINT) if rng.random() < 0.5 else src_prev ^ (1 << rng.randrange(NINT))
        dut.src.value = src
        await RisingEdge(dut.clk)       # ip updates from src this edge (src_q holds src_prev)
        for i in range(NINT):
            s, sp = (src >> i) & 1, (src_prev >> i) & 1
            neg = (mode[i] >> 1) & 1
            if mode[i] & 1:
                if (neg and not s and sp) or (not neg and s and not sp):
                    ip[i] = 1
            else:
                ip[i] = s ^ neg
        src_prev = src
        dut.src.value = src             # hold while reading
        if step % 10 == 0:
            # software write of 1 to ip: sticks for edge, ignored for level
            k = rng.randrange(NINT)
            await bus.write(int_addr(k), 1, 0x1)
            if mode[k] & 1:
                ip[k] = 1
        k = rng.randrange(NINT)
        v = await bus.read(int_addr(k))
        assert v & 1 == ip[k], f"step {step} id {k} mode {mode[k]}"
        # clear edge pending bits between steps so set events stay visible
        for i in range(NINT):
            if mode[i] & 1 and ip[i] and rng.random() < 0.3:
                await bus.write(int_addr(i), 0, 0x1)
                ip[i] = 0


@cocotb.test()
async def ack_masks_one_cycle(dut):
    bus = await idle(dut)
    await bus.write(0x0000, 8)
    # 5 (ctl 6) beats 9 (ctl 2); both edge, enabled, pending
    for i, c in ((5, 6), (9, 2)):
        await bus.write(int_addr(i), 1 << 17, 0x4)
        await bus.write(int_addr(i), (c << 29) | (1 << 17) | (1 << 8) | 1)
    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert int(dut.irq_valid.value) == 1 and int(dut.irq_id.value) == 5
    await RisingEdge(dut.clk)
    dut.ack.value, dut.ack_id.value = 1, 5
    await RisingEdge(dut.clk)
    dut.ack.value = 0
    await ReadOnly()
    assert int(dut.irq_valid.value) == 0, "stale winner visible right after the ack"
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert int(dut.irq_valid.value) == 1 and int(dut.irq_id.value) == 9
    await RisingEdge(dut.clk)
    assert (await bus.read(int_addr(5))) & 1 == 0
    assert (await bus.read(int_addr(9))) & 1 == 1
