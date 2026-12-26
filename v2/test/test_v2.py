# SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
# SPDX-License-Identifier: Apache-2.0
"""Tests for what v2 adds, through the pins only. Author: Nihar Mahesh Jani."""
import os
import random
import zlib

import cocotb

import contract
import host
import protocols as proto
import test as base

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAMS = os.path.join(HERE, "..", "programs")
HAS_SRAM = os.getenv("HAS_SRAM") == "1"


async def start(b, engine, name=None, text=None):
    """Load and run a program, insisting on the stricter timing rule."""
    if text is None:
        with open(os.path.join(PROGRAMS, name + ".mtr")) as f:
            text = f.read()
    prog = contract.Program(text, name or "inline", engine)
    assert not prog.check_contract()[1], f"{name} breaks its timing contract"
    await b.call("load", engine, prog.image(engine))
    await b.call("start", engine)
    await b.tick(10)


@cocotb.test()
async def version_register(dut):
    b = await base.board(dut)
    assert (await b.call("read", 0x31C))[0] == (2 << 4 | HAS_SRAM)


async def host_sends(b, states, skew):
    """Drive one low-speed packet onto D+/D-. Returns the cycle where the bus is back at J."""
    start_at, done = len(b.bus_log), 0
    for k, (dp, dm) in enumerate(states):
        b.set_ext(0, dp)
        b.set_ext(1, dm)
        await b.tick(round((k + 1) * 40 * skew) - done)
        done = round((k + 1) * 40 * skew)
    return start_at + round((len(states) - 1) * 40 * skew)


@cocotb.test()
async def usb_device_answers_ack_in_time(dut):
    b = await base.board(dut)
    b.ext = 0b11111110  # idle J
    await start(b, 0, "usb_ls_dev_rx")
    await start(b, 1, "usb_ls_dev_ack")
    data = b"\xff\x00\xaa\x55\xfe\x7f\x01\x80"
    for skew in (1.0, 1.015, 0.985):
        j_at = await host_sends(b, proto.usb_encode(0xC3, data), skew)
        await b.tick(1400)
        reply = [(v & 1, (v >> 1) & 1) for v in b.bus_log[j_at:]]
        packet, se0 = proto.usb_decode(reply)
        turnaround = next(i for i, s in enumerate(reply) if s == (1, 0)) / 40
        dut._log.info("skew %.3f: ACK starts %.2f bit times after the host's EOP", skew, turnaround)
        assert packet == b"\x80\xd2", packet.hex()
        assert 2.0 <= turnaround <= 6.5  # USB 2.0 limits for a low-speed handshake
        assert 78 <= se0 <= 82
        assert int(dut.uio_oe.value) & 3 == 0, "the device must release the bus"
        assert await b.call("recv", 0) == b"\xc3" + data + proto.usb_crc16(data)
        assert (await b.call("read", host.CTRL_FLAGS))[0] == 0b0010
        await b.call("clear_flag", 1)
    assert not await b.call("late", 0) and not await b.call("late", 1)


@cocotb.test()
async def usb_device_stays_silent_on_a_bad_crc(dut):
    b = await base.board(dut)
    b.ext = 0b11111110
    await start(b, 0, "usb_ls_dev_rx")
    await start(b, 1, "usb_ls_dev_ack")
    j_at = await host_sends(b, proto.usb_encode(0xC3, b"\x11\x22", crc=b"\x00\x00"), 1.0)
    await b.tick(1400)
    assert all(v & 3 == 2 for v in b.bus_log[j_at:]), "nothing may be driven after a bad packet"
    assert (await b.call("read", host.CTRL_FLAGS))[0] == 0


def ethernet_wave(frame, skew=1.0, jitter=None, corrupt=False):
    """Per-clock (RD+, RD-) levels for one 10BASE-T frame as seen at 60 MHz."""
    fcs = zlib.crc32(frame).to_bytes(4, "little")
    body = bytearray(frame)
    if corrupt:
        body[20] ^= 0x04
    halves = []
    for bit in proto.lsb_bits(b"\x55" * 7 + b"\xd5" + bytes(body) + fcs):
        halves += [(bit ^ 1, bit), (bit, bit ^ 1)]
    halves += [(1, 0)] * 6 + [(0, 0)] * 4  # TP_IDL, then idle
    edges = [round(k * 3 * skew) + (jitter.randrange(2) if jitter else 0) for k in range(len(halves) + 1)]
    return [level for k, level in enumerate(halves) for _ in range(edges[k + 1] - edges[k])]


@cocotb.test()
async def ethernet_10base_t_receive(dut):
    b = await base.board(dut)
    b.set_ui(0, 0)
    b.set_ui(1, 0)
    await start(b, 0, "eth_10base_t_rx")
    rng = random.Random(7)
    frame = b"\xff" * 6 + b"\x02MTR\x00\x02" + b"\x88\xb5" + bytes(rng.randrange(256) for _ in range(46))
    cases = [dict(), dict(jitter=random.Random(1)), dict(jitter=random.Random(2)), dict(skew=1.005),
             dict(skew=0.995), dict(corrupt=True), dict()]
    for case in cases:
        for rd_p, rd_n in ethernet_wave(frame, **case):
            b.set_ui(0, rd_p)
            b.set_ui(1, rd_n)
            await b.tick(1)
        await b.tick(100)
        good = (await b.call("read", host.CTRL_FLAGS))[0] & 2
        got = await b.call("read", host.FIFO, 64)
        if case.get("corrupt"):
            assert not good, "a damaged frame must not pass the FCS"
        else:
            assert got == frame + zlib.crc32(frame).to_bytes(4, "little"), f"{case}: {got.hex()}"
            assert good, f"FCS check failed for {case}"
        assert not (await b.call("read", host.CTRL_OVF))[0]
        assert not (await b.call("read", host.CTRL_FIFOS))[0] & 0x10, "nothing extra may be left"
        await b.call("clear_flag", 1)


@cocotb.test(skip=not HAS_SRAM)
async def sram_banks_hold_separate_programs(dut):
    if not HAS_SRAM:  # cocotb still runs a skipped test if a filter names it
        return
    b = await base.board(dut)
    one = contract.Program("set uo5 1\nhalt: jmp halt", "one", 2)
    two = contract.Program("set uo6 1\nhalt: jmp halt", "two", 2)
    for bank, prog in ((5, two), (0, one)):
        await b.call("write", 0x318 + 2, [bank])
        await b.call("load", 2, prog.image(2))
    await b.call("start", 2)
    await b.tick(20)
    assert (b.uo >> 5) & 3 == 0b01, "bank 0 runs"
    # While running, neither a bank switch nor a program write may take effect.
    await b.call("write", 0x318 + 2, [5])
    assert (await b.call("read", 0x318 + 2))[0] == 0
    intruder = contract.Program("set uo4 1", "intruder", 2).words[0]
    await b.call("write", 0x100 + 2, intruder.to_bytes(2, "little"))  # the word it is running
    await b.tick(20)
    assert not (b.uo >> 4) & 1, "a running engine's memory must not change under it"
    await b.call("stop", 2)
    await b.call("write", 0x318 + 2, [5])
    await b.call("write", host.CTRL_RESTART, [4])
    await b.call("start", 2)
    await b.tick(20)
    assert (b.uo >> 5) & 3 == 0b11, "bank 5 runs without reloading anything"
