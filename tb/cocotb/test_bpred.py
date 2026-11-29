"""Branch predictor RTL vs. model/bpred_model.py, cycle by cycle, on a random
mix of loop-like branches, calls and aliasing PCs."""
import random
import cocotb
from cocotb.triggers import RisingEdge, Timer
from common import start
from bpred_model import BPredModel


@cocotb.test()
async def lockstep(dut):
    for s in ("upd_valid", "upd_is_cond", "upd_is_uncond", "upd_taken", "upd_invalidate"):
        getattr(dut, s).value = 0
    dut.upd_pc.value = 0
    dut.upd_target.value = 0
    dut.pc.value = 0
    await start(dut)
    m = BPredModel()
    rng = random.Random(11)
    pcs = [0x1000_0000 + 4 * rng.randrange(4096) for _ in range(80)]
    mism = 0
    for i in range(20000):
        pc = rng.choice(pcs)
        dut.pc.value = pc
        await Timer(1, "ns")
        exp_t, exp_tgt = m.predict(pc)
        got_t = int(dut.pred_taken.value)
        assert got_t == exp_t, f"step {i} pc={pc:#x} taken rtl={got_t} model={exp_t}"
        if exp_t:
            assert int(dut.pred_target.value) == exp_tgt
        kind = rng.random()
        cond, unc = kind < 0.7, 0.7 <= kind < 0.85
        taken = (rng.random() < 0.8) if cond else unc
        tgt = (pc + 4 * rng.randrange(-64, 64)) & 0xFFFF_FFFC
        inval = (not cond and not unc) and exp_t
        dut.upd_valid.value = 1
        dut.upd_pc.value = pc
        dut.upd_is_cond.value = int(cond)
        dut.upd_is_uncond.value = int(unc)
        dut.upd_taken.value = int(taken)
        dut.upd_target.value = tgt
        dut.upd_invalidate.value = int(inval)
        m.update(pc, cond, unc, taken, tgt, inval)
        await RisingEdge(dut.clk)
        dut.upd_valid.value = 0
