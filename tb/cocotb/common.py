"""Shared cocotb helpers for OnionSoC unit tests."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ReadOnly, Timer


async def start(dut, rst_name="rst", cycles=3):
    cocotb.start_soon(Clock(dut.clk, 10, units="ns").start())
    if rst_name and hasattr(dut, rst_name):
        getattr(dut, rst_name).value = 1
        for _ in range(cycles):
            await RisingEdge(dut.clk)
        getattr(dut, rst_name).value = 0
    await RisingEdge(dut.clk)


class RegBus:
    """Drives the simple reg_req/reg_we/reg_addr/... port of a peripheral
    exactly like axil_reg_bridge does (strobe one cycle, data next cycle)."""

    def __init__(self, dut):
        self.dut = dut
        dut.reg_req.value = 0
        dut.reg_we.value = 0
        dut.reg_addr.value = 0
        dut.reg_wdata.value = 0
        dut.reg_wstrb.value = 0

    async def write(self, addr, data, strb=0xF):
        d = self.dut
        d.reg_req.value, d.reg_we.value = 1, 1
        d.reg_addr.value, d.reg_wdata.value, d.reg_wstrb.value = addr, data & 0xFFFF_FFFF, strb
        await RisingEdge(d.clk)
        d.reg_req.value, d.reg_we.value = 0, 0

    async def read(self, addr):
        d = self.dut
        d.reg_req.value, d.reg_we.value, d.reg_addr.value = 1, 0, addr
        await RisingEdge(d.clk)
        d.reg_req.value = 0
        await ReadOnly()
        v = int(d.reg_rdata.value)
        await RisingEdge(d.clk)
        return v


class AxiLiteMem:
    """AXI4-Lite slave memory model with random ready/valid delays.
    Logs every transaction so tests can check the exact bus traffic."""

    def __init__(self, dut, mem, prefix="m_", rng=None, max_delay=2, has_write=True):
        self.d, self.mem, self.p, self.rng = dut, mem, prefix, rng
        self.max_delay = max_delay
        self.log = []
        self.has_write = has_write
        self.sig("arready").value = 0
        self.sig("rvalid").value = 0
        self.sig("rresp").value = 0
        if has_write:
            self.sig("awready").value = 0
            self.sig("wready").value = 0
            self.sig("bvalid").value = 0
            self.sig("bresp").value = 0
        cocotb.start_soon(self._read_loop())
        if has_write:
            cocotb.start_soon(self._write_loop())

    def sig(self, n):
        return getattr(self.d, self.p + n)

    def _delay(self):
        return self.rng.randint(0, self.max_delay) if self.rng else 0

    async def _wait(self, n):
        for _ in range(n):
            await RisingEdge(self.d.clk)

    async def _hs(self, name):
        """Wait (sampling *before* the edge) until `name` is high; return after
        the clock edge on which the handshake completes."""
        await ReadOnly()
        while not int(self.sig(name).value):
            await RisingEdge(self.d.clk)
            await ReadOnly()

    async def _read_loop(self):
        while True:
            await RisingEdge(self.d.clk)
            await ReadOnly()
            if not int(self.sig("arvalid").value):
                continue
            await RisingEdge(self.d.clk)
            await self._wait(self._delay())
            self.sig("arready").value = 1
            await self._hs("arvalid")
            addr = int(self.sig("araddr").value)
            await RisingEdge(self.d.clk)
            self.sig("arready").value = 0
            self.log.append(("R", addr & ~3))
            await self._wait(self._delay())
            self.sig("rdata").value = self.mem.read(addr)
            self.sig("rvalid").value = 1
            await self._hs("rready")
            await RisingEdge(self.d.clk)
            self.sig("rvalid").value = 0

    async def _write_loop(self):
        while True:
            await RisingEdge(self.d.clk)
            await ReadOnly()
            if not (int(self.sig("awvalid").value) and int(self.sig("wvalid").value)):
                continue
            await RisingEdge(self.d.clk)
            await self._wait(self._delay())
            self.sig("awready").value = 1
            self.sig("wready").value = 1
            await self._hs("awvalid")
            addr = int(self.sig("awaddr").value)
            data = int(self.sig("wdata").value)
            strb = int(self.sig("wstrb").value)
            await RisingEdge(self.d.clk)
            self.sig("awready").value = 0
            self.sig("wready").value = 0
            self.mem.write(addr, data, strb)
            self.log.append(("W", addr & ~3))
            await self._wait(self._delay())
            self.sig("bvalid").value = 1
            await self._hs("bready")
            await RisingEdge(self.d.clk)
            self.sig("bvalid").value = 0
