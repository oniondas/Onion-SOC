"""Golden model of the OnionSoC caches (direct-mapped, 16-byte lines).

DCacheModel is write-back / write-allocate exactly like rtl/cache/dcache.sv,
so it predicts not only data but the *bus traffic* the RTL must generate:
every refill (4 word reads) and every dirty eviction (4 word writes).
v2: the RTL moves each line as one AXI4 burst (D-cache: INCR from word 0;
I-cache: WRAP from the missing word), so the per-beat address log is unchanged
for the D-cache and the I-cache log is checked in wrap order. The
cocotb tests compare data, hit/miss counts and the AXI transaction log.
"""
LINE = 16
WORDS = LINE // 4


class Memory:
    """Sparse word-addressed backing store."""

    def __init__(self):
        self.w = {}

    def read(self, a):
        return self.w.get(a & ~3, 0)

    def write(self, a, v, strb=0xF):
        old = self.read(a)
        for i in range(4):
            if strb >> i & 1:
                old = (old & ~(0xFF << 8 * i)) | (v & (0xFF << 8 * i))
        self.w[a & ~3] = old & 0xFFFF_FFFF


class DCacheModel:
    def __init__(self, mem, size=4096):
        self.mem = mem
        self.n = size // LINE
        self.valid = [False] * self.n
        self.dirty = [False] * self.n
        self.tag = [0] * self.n
        self.data = [[0] * WORDS for _ in range(self.n)]
        self.hits = self.misses = self.writebacks = 0
        self.bus = []                    # ('R'|'W', addr) log of AXI transactions

    @staticmethod
    def cacheable(a):
        return (a >> 29) == 0

    def _split(self, a):
        return (a >> 12), (a >> 4) & (self.n - 1), (a >> 2) & 3

    def _fill(self, a):
        tag, idx, _ = self._split(a)
        if self.valid[idx] and self.dirty[idx]:
            base = (self.tag[idx] << 12) | (idx << 4)
            for w in range(WORDS):
                self.mem.write(base + 4 * w, self.data[idx][w])
                self.bus.append(("W", base + 4 * w))
            self.writebacks += 1
        base = (tag << 12) | (idx << 4)
        for w in range(WORDS):
            self.data[idx][w] = self.mem.read(base + 4 * w)
            self.bus.append(("R", base + 4 * w))
        self.valid[idx], self.dirty[idx], self.tag[idx] = True, False, tag

    def access(self, a, we=False, wdata=0, strb=0xF):
        """Word access (a is byte address of the word). Returns read data."""
        if not self.cacheable(a):
            if we:
                self.mem.write(a, wdata, strb)
                self.bus.append(("W", a & ~3))
                return 0
            self.bus.append(("R", a & ~3))
            return self.mem.read(a)
        tag, idx, w = self._split(a)
        if self.valid[idx] and self.tag[idx] == tag:
            self.hits += 1
        else:
            self.misses += 1
            self._fill(a)
        if we:
            old = self.data[idx][w]
            for i in range(4):
                if strb >> i & 1:
                    old = (old & ~(0xFF << 8 * i)) | (wdata & (0xFF << 8 * i))
            self.data[idx][w] = old
            self.dirty[idx] = True
            return 0
        return self.data[idx][w]

    def flush(self):
        for idx in range(self.n):
            if self.valid[idx] and self.dirty[idx]:
                base = (self.tag[idx] << 12) | (idx << 4)
                for w in range(WORDS):
                    self.mem.write(base + 4 * w, self.data[idx][w])
                    self.bus.append(("W", base + 4 * w))
                self.dirty[idx] = False
            self.valid[idx] = False          # v2: flush also invalidates


class ICacheModel:
    def __init__(self, mem, size=4096):
        self.mem = mem
        self.n = size // LINE
        self.valid = [False] * self.n
        self.tag = [0] * self.n
        self.hits = self.misses = 0
        self.miss_log = []
        self.miss_crit = []      # v2: word address that caused each miss (first beat of the WRAP burst)

    def fetch(self, a):
        tag, idx = a >> 12, (a >> 4) & (self.n - 1)
        if self.valid[idx] and self.tag[idx] == tag:
            self.hits += 1
        else:
            self.misses += 1
            self.miss_log.append(a & ~15)
            self.miss_crit.append(a & ~3)
            self.valid[idx], self.tag[idx] = True, tag
        return self.mem.read(a)

    def invalidate(self):
        self.valid = [False] * self.n


def amat(hit_time, miss_rate, miss_penalty):
    """Average memory access time = t_hit + m · t_miss (used in docs/modules/cache.md)."""
    return hit_time + miss_rate * miss_penalty
