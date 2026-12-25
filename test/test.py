# SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
# SPDX-License-Identifier: Apache-2.0
"""Chip-level tests, pins only, so they also run on the gate-level netlist. Author: Nihar Mahesh Jani."""
import os
import sys
import zlib

import cocotb
from cocotb.clock import Clock
from cocotb.task import bridge, resume
from cocotb.triggers import ClockCycles, FallingEdge

import protocols as proto

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sw"))
import host  # noqa: E402
import mtrasm  # noqa: E402


class Board:
    """The world around the chip. Device models run once per clock, on the falling edge."""

    def __init__(self, dut):
        self.dut = dut
        self.ui = 1 << 5       # SPI CS_n high
        self.ext = 0xFF        # what the board puts on uio while the chip is not driving
        self.od_low = 0        # uio lines an open-drain device is holding low
        self.uo = self.bus = 0
        self.devices, self.uo_log, self.bus_log = [], [], []
        self.chip = host.Metronome(resume(self.xfer))

    async def reset(self):
        cocotb.start_soon(Clock(self.dut.clk, 16666, unit="ps").start())
        self.dut.ena.value = 1
        self.dut.ui_in.value = self.ui
        self.dut.uio_in.value = self.ext
        self.dut.rst_n.value = 0
        await ClockCycles(self.dut.clk, 5)
        self.dut.rst_n.value = 1
        await self.tick(2)

    def set_ui(self, n, v):
        self.ui = (self.ui & ~(1 << n)) | (v << n)

    def set_ext(self, n, v):
        self.ext = (self.ext & ~(1 << n)) | (v << n)

    async def tick(self, n=1):
        for _ in range(n):
            await FallingEdge(self.dut.clk)
            self.uo = int(self.dut.uo_out.value)
            out, oe = int(self.dut.uio_out.value), int(self.dut.uio_oe.value)
            self.bus = ((out & oe) | (self.ext & ~oe)) & ~self.od_low & 0xFF
            for device in self.devices:
                device(self)
            self.dut.ui_in.value = self.ui
            self.dut.uio_in.value = self.bus
            self.uo_log.append(self.uo)
            self.bus_log.append(self.bus)

    async def xfer(self, data):
        """One SPI mode-0 transaction at clk/10."""
        out = bytearray()
        self.set_ui(5, 0)
        await self.tick(5)
        for byte in data:
            got = 0
            for i in range(7, -1, -1):
                self.set_ui(6, 0)
                self.set_ui(7, (byte >> i) & 1)
                await self.tick(5)
                got = got << 1 | (self.uo >> 7)
                self.set_ui(6, 1)
                await self.tick(5)
            out.append(got)
        self.set_ui(6, 0)
        await self.tick(5)
        self.set_ui(5, 1)
        await self.tick(5)
        return bytes(out)

    async def call(self, method, *args):
        return await bridge(getattr(self.chip, method))(*args)

    async def run(self, engine, name, edit=None):
        """Assemble a program, insist its timing is proven, load it and start it."""
        with open(os.path.join(HERE, "..", "programs", name + ".mtr")) as f:
            text = f.read()
        if edit:
            assert edit[0] in text
            text = text.replace(*edit)
        prog = mtrasm.Program(text, name, engine)
        assert not prog.check_contract()[1], f"{name} breaks its timing contract"
        await self.call("load", engine, prog.image(engine))
        await self.call("start", engine)
        await self.tick(10)

    def uo_bit(self, n, since=0):
        return [(v >> n) & 1 for v in self.uo_log[since:]]


async def board(dut):
    b = Board(dut)
    await b.reset()
    return b


def widths(samples, level):
    """Lengths of the complete runs of `level`."""
    runs, start = [], None
    for i in range(1, len(samples)):
        if samples[i] == level and samples[i - 1] != level:
            start = i
        elif samples[i] != level and start is not None:
            runs.append(i - start)
            start = None
    return runs


@cocotb.test()
async def host_port(dut):
    b = await board(dut)
    assert await b.call("read", host.CTRL_ID) == b"M"
    await b.call("raise_flag", 2)
    assert (await b.call("read", host.CTRL_FLAGS))[0] == 0b0100
    assert (await b.call("read", host.CTRL_FIFOS))[0] == 0x0F  # every TX has room, every RX is empty


@cocotb.test()
async def uart_tx_bytes_and_edge_timing(dut):
    b = await board(dut)
    await b.run(0, "uart_tx")
    mark = len(b.uo_log)
    await b.call("send", 0, b"Hi!")
    await b.tick(17000)
    line, bit = b.uo_bit(0, mark), 60e6 / 115200
    assert proto.uart_decode(line, bit) == b"Hi!"
    edges = [i for i in range(1, len(line)) if line[i] != line[i - 1]]
    for a, z in zip(edges, edges[1:]):
        if z - a < 9 * bit:  # inside one frame every edge sits on the beat grid
            assert abs((z - a) - round((z - a) / bit) * bit) <= 1.0
    assert not await b.call("late", 0)


async def uart_send(b, pin, byte, bit):
    frame = [0] + [(byte >> i) & 1 for i in range(8)] + [1]
    done = 0
    for k, level in enumerate(frame):
        b.set_ui(pin, level)
        await b.tick(round((k + 1) * bit) - done)
        done = round((k + 1) * bit)


@cocotb.test()
async def uart_rx_with_two_percent_clock_error(dut):
    b = await board(dut)
    b.set_ui(0, 1)
    await b.run(0, "uart_rx")
    for byte, skew in zip(b"\x00\xff\xa5Z", (1.02, 0.98, 1.02, 0.98)):
        await uart_send(b, 0, byte, 60e6 / 115200 * skew)
        await b.tick(300)
    assert await b.call("recv", 0) == b"\x00\xff\xa5Z"


@cocotb.test()
async def uart_autobaud_echo(dut):
    b = await board(dut)
    for baud in (230400, 57600):
        b.set_ui(0, 1)
        await b.run(1, "uart_autobaud")
        bit = 60e6 / baud
        await uart_send(b, 0, ord("U"), bit)
        await b.tick(int(2 * bit))
        for byte in b"ok":
            mark = len(b.uo_log)
            await uart_send(b, 0, byte, bit)
            await b.tick(int(13 * bit))
            assert proto.uart_decode(b.uo_bit(0, mark), bit) == bytes([byte]), f"echo failed at {baud}"


class SpiTargetModel:
    def __init__(self, reply, mode):
        self.bits = [(byte >> (7 - i)) & 1 for byte in reply for i in range(8)]
        self.mode, self.sck, self.cs, self.got = mode, int(mode == 3), 1, []

    def __call__(self, b):
        sck, mosi, cs = b.uo & 1, (b.uo >> 1) & 1, (b.uo >> 2) & 1
        present = (self.mode == 0 and self.cs and not cs) or (not cs and self.sck and not sck)
        if present and self.bits:
            b.set_ui(0, self.bits.pop(0))
        if not cs and sck and not self.sck:
            self.got.append(mosi)
        self.sck, self.cs = sck, cs


@cocotb.test()
async def spi_controller_modes_0_and_3(dut):
    b = await board(dut)
    for mode in (0, 3):
        await b.run(0, f"spi_controller_mode{mode}")
        model = SpiTargetModel(b"\xc3\x5a", mode)
        b.devices = [model]
        await b.call("send", 0, b"\xa5\x3c")
        await b.tick(1500)
        sent = bytes(int("".join(map(str, model.got[n:n + 8])), 2) for n in (0, 8))
        assert len(model.got) == 16 and sent == b"\xa5\x3c"
        assert await b.call("recv", 0) == b"\xc3\x5a"
        assert b.uo & 0b101 == 0b100 | (mode == 3), "bus should return to idle"
        await b.call("stop", 0)


@cocotb.test()
async def spi_target(dut):
    b = await board(dut)
    b.set_ui(2, 1)
    await b.run(1, "spi_target")
    await b.call("send", 1, b"\x96")
    b.set_ui(2, 0)
    await b.tick(20)
    miso = 0
    for i in range(7, -1, -1):
        b.set_ui(1, (0x4B >> i) & 1)
        await b.tick(16)
        miso = miso << 1 | (b.uo >> 1) & 1
        b.set_ui(0, 1)
        await b.tick(16)
        b.set_ui(0, 0)
    await b.tick(20)
    b.set_ui(2, 1)
    await b.tick(20)
    assert miso == 0x96
    assert await b.call("recv", 1) == b"\x4b"


class I2cTargetModel:
    """Acknowledges every byte and stretches the clock after each falling edge."""

    def __init__(self, stretch):
        self.stretch, self.hold, self.sda, self.scl = stretch, 0, 1, 1
        self.bits, self.bytes, self.starts, self.stops = [], [], 0, 0
        self.high_since, self.min_high = None, 10**9

    def __call__(self, b):
        sda, scl = b.bus & 1, (b.bus >> 1) & 1
        if scl and self.scl and sda != self.sda:
            if sda:
                self.stops += 1
            else:
                self.starts += 1
                self.bits = []
        if scl and not self.scl:
            self.high_since = len(b.bus_log)
            if len(self.bits) < 8:
                self.bits.append(sda)
            else:  # ninth clock: our own ACK
                self.bytes.append(int("".join(map(str, self.bits)), 2))
                self.bits = []
        if not scl and self.scl:
            if self.high_since is not None and self.starts > self.stops:
                self.min_high = min(self.min_high, len(b.bus_log) - self.high_since)
            self.hold = self.stretch
            b.od_low = (b.od_low & ~1) | (len(self.bits) == 8)
        self.hold = max(self.hold - 1, 0)
        b.od_low = (b.od_low & ~2) | (2 if self.hold else 0)
        self.sda, self.scl = sda, scl


@cocotb.test()
async def i2c_write_with_clock_stretching(dut):
    b = await board(dut)
    await b.run(1, "i2c_controller")
    model = I2cTargetModel(stretch=500)
    b.devices = [model]
    await b.call("send", 1, b"\xa0\x17\x5c")
    await b.call("raise_flag", 1)
    await b.tick(30000)
    assert model.bytes == [0xA0, 0x17, 0x5C]
    assert (model.starts, model.stops) == (1, 1)
    assert model.min_high >= 240, f"SCL high only {model.min_high} cycles"  # 4 us at 60 MHz
    assert [v & 1 for v in await b.call("recv", 1)] == [0, 0, 0]  # three ACKs


@cocotb.test()
async def usb_low_speed_transmit(dut):
    b = await board(dut)
    b.ext = 0b11111110  # idle J on a low-speed bus: D+ low, D- high
    await b.run(0, "usb_ls_tx")
    await b.tick(50)
    data = b"\xff\xff\x00\x7e\x12\x34\x56\xfc"  # long runs of ones force stuffing
    await b.call("send", 0, b"\xc3" + data)
    mark = len(b.bus_log)
    await b.call("raise_flag", 0)
    await b.tick(5500)
    packet, se0 = proto.usb_decode([(v & 1, (v >> 1) & 1) for v in b.bus_log[mark:]])
    assert packet == b"\x80\xc3" + data + proto.usb_crc16(data)
    assert 78 <= se0 <= 82, f"EOP SE0 was {se0} cycles"
    assert not await b.call("late", 0)


@cocotb.test()
async def usb_low_speed_receive_with_clock_recovery(dut):
    b = await board(dut)
    b.ext = 0b11111110
    await b.run(0, "usb_ls_rx")
    data = b"\xff\x00\xaa\x55\xfe\x7f\x01\x80"
    for skew, crc, good in ((1.015, None, True), (0.985, None, True), (1.0, b"\x00\x00", False)):
        states = proto.usb_encode(0x4B, data, crc)
        done = 0
        for k, (dp, dm) in enumerate(states):
            b.set_ext(0, dp)
            b.set_ext(1, dm)
            await b.tick(round((k + 1) * 40 * skew) - done)
            done = round((k + 1) * 40 * skew)
        await b.tick(200)
        flags = (await b.call("read", host.CTRL_FLAGS))[0]
        got = await b.call("recv", 0)
        assert got == b"\x4b" + data + (crc or proto.usb_crc16(data)), f"skew {skew}: {got.hex()}"
        assert bool(flags & 2) == good
        await b.call("clear_flag", 1)
        await b.call("write", host.CTRL_RESTART, [1])


@cocotb.test()
async def ethernet_10base_t_frame(dut):
    b = await board(dut)
    await b.run(0, "eth_10base_t_tx")
    frame = (b"\xff" * 6 + b"\x02MTR\x00\x01" + b"\x88\xb5" + b"Metronome says hello".ljust(46, b"."))
    await b.call("send", 0, frame)
    mark = len(b.uo_log)
    await b.call("raise_flag", 0)
    await b.tick(4000)
    wire, idle = proto.manchester_decode(b.uo_bit(0, mark), b.uo_bit(1, mark))
    assert wire == b"\x55" * 7 + b"\xd5" + frame + zlib.crc32(frame).to_bytes(4, "little")
    assert idle >= 15, "TP_IDL must last at least 250 ns"
    assert not await b.call("late", 0)


@cocotb.test()
async def ws2812_leds(dut):
    b = await board(dut)
    await b.run(2, "ws2812")
    mark = len(b.uo_log)
    await b.call("send", 2, b"\x0f\xa0\x81")
    await b.tick(2200)
    highs = widths(b.uo_bit(3, mark), 1)
    assert len(highs) == 24 and all(h in (25, 50) for h in highs), highs
    assert bytes(int("".join("1" if h > 37 else "0" for h in highs[n:n + 8]), 2) for n in (0, 8, 16)) == b"\x0f\xa0\x81"


@cocotb.test()
async def can_frame(dut):
    b = await board(dut)
    await b.run(3, "can_tx")
    ident, payload = 0x014, b"\x00\x00\xf8"  # plenty of equal-bit runs
    head = f"0{ident:011b}000{len(payload):04b}"
    await b.call("send", 3, bytes([int(head[:8], 2), int(head[8:16], 2), int(head[16:], 2) << 5]) + payload)
    mark = len(b.uo_log)
    await b.call("raise_flag", 3)
    await b.tick(12000)
    assert proto.can_decode(b.uo_bit(4, mark), 120) == (ident, payload, True)


@cocotb.test()
async def two_engines_one_measures_the_other(dut):
    b = await board(dut)
    await b.run(0, "uart_tx")
    await b.run(1, "sniffer", edit=(".pin probe ui1", ".pin probe uo0"))
    await b.call("send", 0, b"U")
    await b.tick(7000)
    raw = await b.call("recv", 1)
    got = [int.from_bytes(raw[i:i + 2], "big") for i in range(0, len(raw), 2)]
    assert len(got) == 4 and all(520 <= w <= 522 for w in got), got


@cocotb.test()
async def one_wire_presence(dut):
    b = await board(dut)
    await b.run(2, "onewire_reset")
    state = dict(low=0, wait=0, hold=0, resets=[])

    def device(b):
        if not (b.bus >> 2) & 1 and not state["hold"]:
            state["low"] += 1
        elif state["low"] > 20000:
            state["resets"].append(state["low"])
            state["low"], state["wait"] = 0, 2000
        if state["wait"]:
            state["wait"] -= 1
            if not state["wait"]:
                state["hold"] = 6000
        state["hold"] = max(state["hold"] - 1, 0)
        b.od_low = 4 if state["hold"] else 0

    for present in (True, False):
        b.devices = [device] if present else []
        b.od_low = 0
        await b.call("raise_flag", 2)
        await b.tick(36000)
        assert ((await b.call("recv", 2))[0] >> 7) == (0 if present else 1)
    assert 28800 <= state["resets"][0] <= 28920


@cocotb.test()
async def ps2_receive(dut):
    b = await board(dut)
    b.set_ui(0, 1)
    b.set_ui(1, 1)
    await b.run(3, "ps2_rx")
    for code in (0x1C, 0xF0):
        parity = 1 ^ (bin(code).count("1") & 1)
        for level in [0] + [(code >> i) & 1 for i in range(8)] + [parity, 1]:
            b.set_ui(1, level)
            await b.tick(50)
            b.set_ui(0, 0)
            await b.tick(100)
            b.set_ui(0, 1)
            await b.tick(50)
    assert await b.call("recv", 3) == b"\x1c\xf0"


@cocotb.test()
async def fault_injection_one_clock_glitch(dut):
    b = await board(dut)
    await b.run(0, "glitch_uart")
    mark = len(b.uo_log)
    await b.call("send", 0, b"\x55")
    await b.tick(6000)
    assert widths(b.uo_bit(0, mark), 0).count(1) == 1


@cocotb.test()
async def a_broken_contract_is_reported_twice(dut):
    b = await board(dut)
    prog = mtrasm.Program(".beat_cycles 4\nset uo0 1 beat\n" + "nop\n" * 6 + "set uo0 0 beat\nend: jmp end", "late")
    assert prog.check_contract()[1], "the assembler should reject this"
    await b.call("load", 0, prog.image(0))
    await b.call("start", 0)
    await b.tick(40)
    assert await b.call("late", 0), "and the silicon should notice as well"
    await b.call("stop", 0)  # otherwise the looping program misses again straight away
    await b.call("write", host.CTRL_STATUS, [1])
    assert not await b.call("late", 0)


@cocotb.test()
async def engines_hand_over_with_flags(dut):
    b = await board(dut)
    first = mtrasm.Program("wait flag 2\nirq 3\nhalt: jmp halt", "a", 2)
    second = mtrasm.Program("wait flag 3\nset uo5 1\nhalt: jmp halt", "b", 3)
    for engine, prog in ((2, first), (3, second)):
        await b.call("load", engine, prog.image(engine))
        await b.call("start", engine)
    assert not (b.uo >> 5) & 1
    await b.call("raise_flag", 2)
    await b.tick(10)
    assert (b.uo >> 5) & 1


@cocotb.test()
async def fifo_limits_and_port_separation(dut):
    b = await board(dut)
    # Overfill a 16-byte TX FIFO while the engine is stopped: the extra bytes must be refused.
    with open(os.path.join(HERE, "..", "programs", "uart_tx.mtr")) as f:
        fast = mtrasm.Program(f.read().replace(".beat 115200", ".beat_cycles 8"), "fast", 1)
    await b.call("load", 1, fast.image(1))
    await b.call("send", 1, bytes(range(20)))
    assert not (await b.call("read", host.CTRL_FIFOS))[0] & 2, "TX 1 should report full"
    mark = len(b.uo_log)
    await b.call("start", 1)
    await b.tick(2500)
    assert proto.uart_decode(b.uo_bit(0, mark), 8) == bytes(range(16))
    # TX and RX share an address: writing one must never consume the other.
    pair = mtrasm.Program("set uo2 1\nin uo2 8\npush\nin ui3 8\npush\nhalt: jmp halt", "pair", 2)
    await b.call("load", 2, pair.image(2))
    await b.call("start", 2)
    await b.tick(50)
    await b.call("send", 2, b"x")
    assert await b.call("recv", 2) == b"\xff\x00"
