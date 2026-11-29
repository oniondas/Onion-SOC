# Interconnect — `axil_xbar` and `axil_reg_bridge`

Files: `rtl/bus/axil_xbar.sv`, `rtl/bus/axil_reg_bridge.sv`. Test: `tb/cocotb/test_xbar.py`
(through `tb/cocotb/wrappers/xbar_wrap.sv`: 2 masters, 2 SRAM slaves, unmapped space).

## 1. What

```
 M0 (D-cache) ──┐                                    ┌─► bridge ─► ROM
                ├─► round-robin ─► address decoder ──┼─► bridge ─► SRAM
 M1 (I-cache) ──┘    arbiter        (addr & MASK)    ├─► …          (9 slaves)
                                     == BASE          └─► default slave: DECERR
```
A **shared-path** AXI4-Lite interconnect: one transaction is in flight at a time. Every slave sits
behind an `axil_reg_bridge`, which turns the five AXI channels into a one-cycle request strobe.

## 2. Arbitration

```
req[m]  = ARVALID[m] ∨ AWVALID[m]
winner  = first m with req[m] in the order rr+1, rr+2, …, rr   (mod NM)
```
* The grant is **combinational while idle**, so a request is forwarded in the cycle it appears,
  with no arbitration bubble. It is then **locked** (`own_q`, `slv_q`, `wr_q`) until the
  transaction's last handshake (R for a read, B for a write), so every master sees an atomic
  transaction and the slave select cannot change mid-transfer.
* Round-robin (the pointer is the last winner) gives starvation freedom: with *N* masters each one
  waits at most *N − 1* transactions. `test_xbar` checks fairness with both masters saturating the bus.
* A master presents either a read or a write, never both at once (true for both caches), so
  `cur_wr = AWVALID[winner]` is enough to pick the channel.

## 3. Decode and the default slave

Slave *s* is selected when `(addr & MASK[s]) == BASE[s]`. With base/mask pairs a decode is one
32-bit AND-compare per slave, and the address map stays a top-level parameter
(`soc_top.sv`, matching [memory_map.md](../spec/memory_map.md)). If no slave matches, the
internal **default slave** completes the transaction with `DECERR` (resp = 11) and RDATA = 0.
A wild pointer therefore can never hang the bus. v1 does not turn DECERR into a CPU exception
(known limitation, see the report).

## 4. `axil_reg_bridge` — the timing contract every peripheral relies on

```
cycle      0                1                 2
AR/AW+W    hs ─► reg_req=1  (access happens)
R/B                          RVALID/BVALID=1  (held until RREADY/BREADY)
```
* `reg_req` is a one-cycle strobe; `reg_addr` stays stable until the response completes, so a
  synchronous RAM addressed by `reg_addr` keeps its output stable while RVALID waits for RREADY.
* Read data must be valid the cycle **after** the strobe (registered read or synchronous RAM).
* A write needs AW and W together, which both cache masters always present. If a read and a write
  arrive in the same cycle the read wins (cannot happen behind the xbar, which serialises).

**Why a bridge per slave?** The AXI handshake rules (VALID must not wait for READY, hold
until accepted, backpressure on R/B) exist in exactly one module and are verified once. Each
peripheral is then a plain register file with `req/we/addr/wdata/wstrb → rdata`.

**Cost.** Best case 2 cycles per single-beat read (AR → R) and 2 per write (AW+W → B). That is the
`t_word = 2` used in the cache miss-penalty maths (cache.md §2).

## 5. Trade-off: shared path vs. full crossbar

A full crossbar would let an I-cache refill from SRAM overlap a D-cache access to a peripheral.
For a single-issue in-order core the two caches miss in the same cycle rarely: the I-cache misses on
< 1.4 % of fetches and the D-cache on 2.5 % of accesses (CoreMark). The expected overlap is therefore
≪ 1 % of cycles, while a 2 × 9 crossbar doubles the muxing and needs per-slave arbiters. That is
the reason for the shared path in v1. With AXI4 bursts and a DMA master (v2), a real crossbar becomes
worthwhile.

## 6. Verification

`test_xbar` runs 2 masters × random reads/writes with random byte strobes and random R/B
backpressure to two SRAM slaves and to unmapped addresses. It checks:
* every read value against a Python shadow memory, which is updated in the order that the bus granted the writes;
* DECERR and RDATA = 0 for unmapped addresses;
* no deadlock (watchdog timeout);
* each master's share of grants (round-robin fairness).

At system level every instruction fetch, load and store in the 49 ISA tests, CoreMark, Dhrystone and
the demo crosses this interconnect.
