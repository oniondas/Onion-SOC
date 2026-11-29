"""Golden model of rtl/core/bpred.sv: 2-bit BHT (256) + direct-mapped BTB (32).

Used two ways:
 1. cocotb drives identical lookup/update sequences into the RTL and compares
    every prediction bit-for-bit;
 2. `simulate_trace()` replays a branch trace to estimate accuracy for design
    space exploration (e.g. BHT/BTB sizing in docs/modules/bpred.md).
"""


class BPredModel:
    def __init__(self, bht_bits=8, btb_bits=5):
        self.bht_bits, self.btb_bits = bht_bits, btb_bits
        self.bht = [1] * (1 << bht_bits)                 # weakly not-taken
        n = 1 << btb_bits
        self.vld = [False] * n
        self.tag = [0] * n
        self.tgt = [0] * n
        self.unc = [False] * n

    def _bi(self, pc):
        return (pc >> 2) & ((1 << self.bht_bits) - 1)

    def _ti(self, pc):
        return (pc >> 2) & ((1 << self.btb_bits) - 1)

    def _tag(self, pc):
        return pc >> (self.btb_bits + 2)

    def predict(self, pc):
        i = self._ti(pc)
        hit = self.vld[i] and self.tag[i] == self._tag(pc)
        taken = hit and (self.unc[i] or (self.bht[self._bi(pc)] >> 1) == 1)
        return taken, (self.tgt[i] << 2) & 0xFFFF_FFFF

    def update(self, pc, is_cond, is_uncond, taken, target, invalidate):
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
        elif invalidate:
            self.vld[i] = False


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
