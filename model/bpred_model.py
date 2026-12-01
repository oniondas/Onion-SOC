"""Golden model of rtl/core/bpred.sv: 2-bit BHT (256) + direct-mapped BTB (32)
+ return-address stack (v2, RAS_DEPTH entries, circular, committed at EX with a 1-deep bypass).

Used two ways:
 1. cocotb drives identical lookup/update sequences into the RTL and compares
    every prediction bit-for-bit;
 2. `simulate_trace()` replays a branch trace to estimate accuracy for design
    space exploration (e.g. BHT/BTB sizing in docs/modules/bpred.md).
"""


class BPredModel:
    def __init__(self, bht_bits=8, btb_bits=5, ras_depth=4):
        self.bht_bits, self.btb_bits = bht_bits, btb_bits
        self.ras_depth = ras_depth
        self.ras = [0] * max(ras_depth, 1)
        self.tos = 0                                      # index of the top entry
        self.bht = [1] * (1 << bht_bits)                 # weakly not-taken
        n = 1 << btb_bits
        self.vld = [False] * n
        self.tag = [0] * n
        self.tgt = [0] * n
        self.unc = [False] * n
        self.ret = [False] * n                            # BTB entry is a function return

    def _bi(self, pc):
        return (pc >> 2) & ((1 << self.bht_bits) - 1)

    def _ti(self, pc):
        return (pc >> 2) & ((1 << self.btb_bits) - 1)

    def _tag(self, pc):
        return pc >> (self.btb_bits + 2)

    def ras_view(self, ex_call=False, ex_ret=False, ex_link=0):
        """Top of stack as IF must see it: the committed stack with the EX instruction's
        push/pop already applied (bypass), because that instruction commits this cycle."""
        if self.ras_depth == 0:
            return 0
        if ex_call:
            return ex_link & 0xFFFF_FFFC
        if ex_ret:
            return self.ras[(self.tos - 1) % self.ras_depth]
        return self.ras[self.tos]

    def predict(self, pc, ex_call=False, ex_ret=False, ex_link=0):
        i = self._ti(pc)
        hit = self.vld[i] and self.tag[i] == self._tag(pc)
        taken = hit and (self.unc[i] or (self.bht[self._bi(pc)] >> 1) == 1)
        if hit and self.ret[i] and self.ras_depth:
            return taken, self.ras_view(ex_call, ex_ret, ex_link)
        return taken, (self.tgt[i] << 2) & 0xFFFF_FFFF

    def update(self, pc, is_cond, is_uncond, taken, target, invalidate,
               is_call=False, is_ret=False, link=0):
        if is_cond:
            b = self._bi(pc)
            c = self.bht[b]
            self.bht[b] = min(c + 1, 3) if taken else max(c - 1, 0)
        i = self._ti(pc)
        if taken and (is_cond or is_uncond):
            self.vld[i] = True
            self.tag[i] = self._tag(pc)
            self.tgt[i] = target >> 2
            self.unc[i] = is_uncond
            self.ret[i] = is_ret
        elif invalidate:
            self.vld[i] = False
        if self.ras_depth:
            if is_call:
                self.tos = (self.tos + 1) % self.ras_depth
                self.ras[self.tos] = link & 0xFFFF_FFFC
            elif is_ret:
                self.tos = (self.tos - 1) % self.ras_depth


def simulate_trace(events, **kw):
    """events: iterable of (pc, is_cond, is_uncond, taken, target).
    Returns (n_ctrl, n_mispredict)."""
    m = BPredModel(**kw)
    n = miss = 0
    for pc, cond, unc, taken, tgt in events:
        p_taken, p_tgt = m.predict(pc)
        n += 1
        if p_taken != taken or (taken and p_tgt != tgt):
            miss += 1
        m.update(pc, cond, unc, taken, tgt, False)
    return n, miss
