"""Branch predictor RTL vs. model/bpred_model.py, cycle by cycle, on a random
mix of loop-like branches, calls and aliasing PCs.
v2: also calls/returns (RAS push/pop at commit) with the EX bypass driven at random,
checking the predicted target of return entries and the ras_top_o view."""
import random
import cocotb
from cocotb.triggers import RisingEdge, Timer
from common import start
from bpred_model import BPredModel


@cocotb.test()
async def lockstep(dut):
    for s in ("upd_valid", "upd_is_cond", "upd_is_uncond", "upd_taken", "upd_invalidate",
              "upd_is_call", "upd_is_ret", "ex_call", "ex_ret"):
        getattr(dut, s).value = 0
    dut.upd_link.value = 0
    dut.ex_link.value = 0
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
        # EX bypass view: a call or a return sitting in EX this cycle
        bk = rng.random()
        ex_call, ex_ret = bk < 0.15, 0.15 <= bk < 0.3
        ex_link = (rng.randrange(1 << 30) << 2)
        dut.ex_call.value = int(ex_call)
        dut.ex_ret.value = int(ex_ret)
        dut.ex_link.value = ex_link
        await Timer(1, "ns")
        exp_t, exp_tgt = m.predict(pc, ex_call, ex_ret, ex_link)
        got_t = int(dut.pred_taken.value)
        assert got_t == exp_t, f"step {i} pc={pc:#x} taken rtl={got_t} model={exp_t}"
        if exp_t:
            assert int(dut.pred_target.value) == exp_tgt, f"step {i} target"
        assert int(dut.ras_top_o.value) == m.ras_view(ex_call, ex_ret, ex_link), f"step {i} ras view"
        kind = rng.random()
        cond, unc = kind < 0.6, 0.6 <= kind < 0.85
        is_call = unc and rng.random() < 0.4
        is_ret = unc and not is_call and rng.random() < 0.5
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
        link = (pc + 4) & 0xFFFF_FFFF
        dut.upd_is_call.value = int(is_call)
        dut.upd_is_ret.value = int(is_ret)
        dut.upd_link.value = link
        m.update(pc, cond, unc, taken, tgt, inval, is_call, is_ret, link)
        await RisingEdge(dut.clk)
        dut.upd_valid.value = 0
