"""Board model for the firmware-level cocotb tests of the OnionSoC driver layer.

Everything here is event driven: a coroutine sleeps until a pin changes, so the
simulator runs at close to native Verilator speed between events. The models:
  console      the firmware's SIM_PUTC characters (soc_tb.con_tog / con_char)
  UART         TX decoder at the firmware's bit time; send() drives RX frames
  SPI slave    modes 0-3, MSB/LSB first; answers byte i with 0xC3 ^ (29 i)
  I2C EEPROM   24C02-style target at 0x50 (pointer write, auto-increment read),
               bit level, same behaviour as the Verilator bench's C++ model
  pulses()     widths of high and low phases of any pin
"""
import os
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, FallingEdge, ClockCycles, Edge, First, Event, ReadOnly, Timer
from cocotb.utils import get_sim_time

CLK_NS = 10


def cyc(n):
    """Trigger after n clock periods. ClockCycles(clk, n) would run one Python
    callback per clock edge; a Timer runs none, which is what keeps long UART
    frames and timeouts cheap."""
    return Timer(max(1, int(n)) * CLK_NS, units="ns")


def now(_=None):
    return int(get_sim_time(units="ns")) // CLK_NS


class Board:
    def __init__(self, dut, uart_div=4):
        self.d = dut
        self.div = uart_div
        self.lines = []
        self._cur = bytearray()
        self.line_ev = Event()
        self.uart_rx = []              # bytes the chip sent on UART TX: (cycle, byte)
        self.uart_errors = []
        self.spi_mode = (0, 0)
        self.spi_rx = []               # bytes the SPI slave received from the master
        self.spi_frames = 0
        self.eeprom = [(i * 7 + 3) & 0xFF for i in range(256)]
        self.i2c_log = []
        self._next = 0

    # ------------------------------------------------------------ start / run
    async def start(self):
        d = self.d
        d.uart_loop.value = 0
        d.uart_rx_drv.value = 1
        d.spi_loop.value = 0
        d.spi_miso_drv.value = 1
        d.gpio_loop.value = 0
        d.gpio_drv.value = 0
        d.sda_tgt_low.value = 0
        d.scl_tgt_low.value = 0
        d.rst_ni.value = 0
        if os.environ.get("CLK_INTERNAL") != "1":      # else soc_tb.sv makes the clock
            cocotb.start_soon(Clock(d.clk, CLK_NS, units="ns").start())
        await cyc(10)
        d.rst_ni.value = 1
        for c in (self._console(), self._uart_tx(), self._spi_slave(), self._i2c_target()):
            cocotb.start_soon(c)

    async def _console(self):
        d = self.d
        while True:
            await Edge(d.con_tog)
            c = int(d.con_char.value)
            if c == 10:
                line = self._cur.decode("latin-1")
                self._cur = bytearray()
                self.lines.append(line)
                d._log.info("fw| %s", line)
                self.line_ev.set()
            else:
                self._cur.append(c)

    async def wait_line(self, prefix, timeout=2_000_000):
        """Wait for the next console line (after the last one matched) that
        starts with prefix; return it."""
        t_end = now() + timeout
        i = self._next
        while True:
            while i < len(self.lines):
                if self.lines[i].startswith(prefix):
                    self._next = i + 1
                    return self.lines[i]
                i += 1
            self.line_ev.clear()
            left = t_end - now()
            assert left > 0, f"timeout waiting for console line {prefix!r}"
            await First(self.line_ev.wait(), cyc(left))

    # ------------------------------------------------------------ UART
    async def _uart_tx(self):
        d = self.d
        while True:
            await FallingEdge(d.uart_tx)
            t0 = now()
            bit = self.div + 1
            await Timer((bit // 2) * CLK_NS + CLK_NS // 2, units="ns")   # mid-bit, between edges
            if int(d.uart_tx.value) != 0:
                self.uart_errors.append(("glitch", t0))
                continue
            v = 0
            for i in range(8):
                await cyc(bit)
                v |= int(d.uart_tx.value) << i
            await cyc(bit)
            if int(d.uart_tx.value) != 1:
                self.uart_errors.append(("framing", t0, v))
                continue
            self.uart_rx.append((t0, v))

    async def uart_send(self, data, gap_bits=0):
        """Drive 8N1 frames into UART RX, back to back; one bit = div + 1 clocks."""
        d = self.d
        bit = self.div + 1
        for b in data:
            for lvl in [0] + [(b >> i) & 1 for i in range(8)] + [1]:
                d.uart_rx_drv.value = lvl
                await cyc(bit)
            if gap_bits:
                await cyc(gap_bits * bit)

    async def uart_collect(self, n, timeout=200_000):
        """Wait until n more bytes have arrived on UART TX; return them."""
        k = len(self.uart_rx)
        t_end = now() + timeout
        while len(self.uart_rx) < k + n:
            assert now() < t_end, f"UART: got {len(self.uart_rx) - k} of {n} bytes"
            await cyc(200)
        return [b for _, b in self.uart_rx[k:k + n]], [t for t, _ in self.uart_rx[k:k + n]]

    # ------------------------------------------------------------ SPI slave
    @staticmethod
    def spi_reply(i):
        return 0xC3 ^ ((29 * i) & 0xFF)

    async def _spi_slave(self):
        d = self.d
        while True:
            await FallingEdge(d.spi_cs_n)
            cpol, cpha = self.spi_mode[0] >> 1, self.spi_mode[0] & 1
            lsb = self.spi_mode[1]
            idx, k, rx = 0, 0, 0

            def bit_of(b, j):
                return (b >> (j if lsb else 7 - j)) & 1

            tx = self.spi_reply(0)
            if cpha == 0:
                d.spi_miso_drv.value = bit_of(tx, 0)
            while True:
                r = await First(Edge(d.spi_sck), RisingEdge(d.spi_cs_n))
                if int(d.spi_cs_n.value):
                    break
                leading = int(d.spi_sck.value) != cpol
                mosi = int(d.spi_mosi.value)
                if (cpha == 0) == leading:          # sample edge
                    if lsb:
                        rx |= mosi << k
                    else:
                        rx = (rx << 1) | mosi
                    if cpha == 1:
                        k += 1
                else:                               # shift edge
                    if cpha == 0:
                        k += 1
                        if k < 8:
                            d.spi_miso_drv.value = bit_of(tx, k)
                    else:
                        d.spi_miso_drv.value = bit_of(tx, k)
                if k == 8:
                    self.spi_rx.append(rx & 0xFF)
                    idx += 1
                    k, rx = 0, 0
                    tx = self.spi_reply(idx)
                    if cpha == 0:
                        d.spi_miso_drv.value = bit_of(tx, 0)
            self.spi_frames += 1

    # ------------------------------------------------------------ I2C EEPROM
    async def _i2c_target(self):
        """Bit-level 24C02 at 0x50. Changes SDA only while SCL is low."""
        d = self.d
        mode, cnt, sh, byte, ack_in = 0, 0, 0, 0, 1
        first = reading = next_tx = ptr_next = False
        ptr = 0
        pscl, psda = 1, 1

        def drive(low):
            d.sda_tgt_low.value = 1 if low else 0

        def tx_bit():
            drive(not ((byte >> (7 - cnt)) & 1))

        while True:
            await First(Edge(d.scl), Edge(d.sda))
            scl, sda = int(d.scl.value), int(d.sda.value)
            if scl and pscl and psda != sda:              # START / STOP
                drive(False)
                if not sda:
                    mode, cnt, sh, first = 1, 0, 0, True
                    self.i2c_log.append("S")
                else:
                    mode = 0
                    self.i2c_log.append("P")
            elif scl and not pscl:                        # rising: sample
                if mode == 1:
                    sh = ((sh << 1) | sda) & 0xFF
                    cnt += 1
                elif mode == 4:
                    ack_in = sda
            elif pscl and not scl:                        # falling: drive
                if mode == 1 and cnt == 8:
                    if first:
                        ok = (sh >> 1) == 0x50
                        first = False
                        reading = bool(sh & 1)
                        next_tx = ok and reading
                        ptr_next = ok and not reading
                        self.i2c_log.append(("A", sh, ok))
                    else:
                        ok = not reading
                        if ptr_next:
                            ptr, ptr_next = sh, False
                        else:
                            self.eeprom[ptr] = sh
                            ptr = (ptr + 1) & 0xFF
                        next_tx = False
                    drive(ok)
                    mode = 2 if ok else 0
                elif mode == 2:
                    drive(False)
                    cnt, sh = 0, 0
                    if next_tx:
                        byte = self.eeprom[ptr]
                        ptr = (ptr + 1) & 0xFF
                        mode = 3
                        tx_bit()
                    else:
                        mode = 1
                elif mode == 3:
                    cnt += 1
                    if cnt < 8:
                        tx_bit()
                    else:
                        drive(False)
                        mode = 4
                elif mode == 4:
                    if ack_in == 0:
                        byte = self.eeprom[ptr]
                        ptr = (ptr + 1) & 0xFF
                        cnt, mode = 0, 3
                        tx_bit()
                    else:
                        mode = 0
            pscl, psda = scl, sda

    # ------------------------------------------------------------ pins
    async def pulses(self, sig, n_edges, timeout=100_000):
        """Record n_edges transitions of sig; return [(level_after, cycle)]."""
        out = []
        t_end = now() + timeout
        while len(out) < n_edges:
            r = await First(Edge(sig), cyc(max(1, t_end - now())))
            if now() >= t_end:
                break
            out.append((int(sig.value), now()))
        return out

    async def wait_exit(self, max_cycles=10_000_000):
        d = self.d
        await First(RisingEdge(d.sim_exit_valid), cyc(max_cycles))
        await cyc(5)
        assert int(d.sim_exit_valid.value), "firmware never exited"
        return int(d.sim_exit_code.value)
