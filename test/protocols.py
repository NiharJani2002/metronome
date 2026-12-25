# SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
# SPDX-License-Identifier: Apache-2.0
"""Independent protocol checkers and device models. Author: Nihar Mahesh Jani.

Nothing here shares code with the chip or the golden model. The CRCs are the textbook
MSB-first forms (Ethernet uses zlib), so the hardware's right-shifting LFSR is checked
against a second derivation rather than against itself.
"""


def bit_reverse(value, width):
    return int(f"{value:0{width}b}"[::-1], 2)


def crc_bits(bits, poly, width, init):
    crc = init
    for b in bits:
        top = (crc >> (width - 1)) & 1
        crc = (crc << 1) & ((1 << width) - 1)
        if top ^ b:
            crc ^= poly
    return crc


def lsb_bits(data):
    return [(byte >> i) & 1 for byte in data for i in range(8)]


def lsb_bytes(bits):
    return bytes(sum(b << i for i, b in enumerate(bits[n:n + 8])) for n in range(0, len(bits) - 7, 8))


def usb_crc16(data):
    crc = crc_bits(lsb_bits(data), 0x8005, 16, 0xFFFF) ^ 0xFFFF
    return bit_reverse(crc, 16).to_bytes(2, "little")


def usb_encode(pid, data, crc=None):
    """Return the line states (dp, dm) of one low-speed DATA packet, one per bit time."""
    payload = bytes([0x80, pid]) + bytes(data) + (usb_crc16(data) if crc is None else crc)
    level, ones, states = 0, 0, []
    for b in lsb_bits(payload):
        for wire in [b] + ([0] if b and ones == 5 else []):
            ones = ones + 1 if wire else 0
            level = level if wire else level ^ 1
            states.append((level, level ^ 1))
    return states + [(0, 0), (0, 0), (0, 1)]


def usb_decode(trace, bit=40):
    """Decode (dp, dm) samples. Returns (bytes, length of SE0 in cycles)."""
    start = next(i for i, s in enumerate(trace) if s == (1, 0))
    prev, ones, bits, pos = 0, 0, [], start + bit // 2
    while trace[pos] != (0, 0):
        dp, dm = trace[pos]
        assert dp != dm, "illegal differential state"
        b = int(dp == prev)
        prev = dp
        if ones == 6:
            assert b == 0, "stuffing violation"
            ones = 0
        else:
            bits.append(b)
            ones = ones + 1 if b else 0
        pos += bit
    first = next(i for i in range(pos - bit, len(trace)) if trace[i] == (0, 0))
    after = next(i for i in range(first, len(trace)) if trace[i] != (0, 0))
    return lsb_bytes(bits), after - first


def uart_decode(samples, bit):
    """8N1 decoder for a list of per-cycle line levels."""
    out, i = bytearray(), 1
    while i < len(samples):
        if samples[i - 1] == 1 and samples[i] == 0:
            centre = [int(i + bit * (1.5 + k)) for k in range(9)]
            if centre[-1] >= len(samples):
                break
            assert samples[centre[8]] == 1, "framing error"
            out.append(sum(samples[centre[k]] << k for k in range(8)))
            i = centre[8]
        i += 1
    return bytes(out)


def manchester_decode(plus, minus, half=3):
    """Decode 10BASE-T from the two output traces. Returns (frame bytes, idle-high cycles)."""
    start = next(i for i in range(len(plus)) if plus[i] or minus[i])
    bits, pos = [], start
    while True:
        first, second = plus[pos + 1], plus[pos + half + 1]
        if first == second:
            break
        for p in (pos, pos + half):  # every half bit must be flat, differential and 3 clocks wide
            assert len(set(plus[p:p + half])) == 1 and all(a != b for a, b in zip(plus[p:p + half], minus[p:p + half]))
        bits.append(second)
        pos += 2 * half
    high = 0
    while plus[pos + high]:
        high += 1
    return lsb_bytes(bits), high


def can_decode(samples, bit):
    """Decode one base-format frame. Returns (id, data, crc_ok)."""
    start = next(i for i in range(1, len(samples)) if samples[i - 1] == 1 and samples[i] == 0)
    pos = start + bit // 2
    bits, run, last, need = [], 0, None, 19
    while len(bits) < need:
        b = samples[pos]
        pos += bit
        if run == 5:
            assert b != last, "stuffing violation"
            run, last = 1, b
            continue
        run = run + 1 if b == last else 1
        last = b
        bits.append(b)
        if len(bits) == 19:
            need = 19 + 8 * int("".join(map(str, bits[15:19])), 2) + 15
    if run == 5:
        assert samples[pos] != last, "missing stuff bit after CRC"
        pos += bit
    assert all(samples[pos + k * bit] == 1 for k in range(10)), "trailer must be recessive"
    number = lambda seq: int("".join(map(str, seq)), 2)
    data = bits[19:-15]
    ok = crc_bits(bits[:-15], 0x4599, 15, 0) == number(bits[-15:])
    return number(bits[1:12]), bytes(number(data[n:n + 8]) for n in range(0, len(data), 8)), ok
