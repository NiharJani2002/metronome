# SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
# SPDX-License-Identifier: Apache-2.0
"""Host driver for Metronome over SPI. Author: Nihar Mahesh Jani.

I keep it transport-agnostic: give it any function that runs one SPI mode-0 transaction
(CS low, bytes out, same number of bytes in, CS high) and it works on MicroPython or CPython.
"""

CTRL_RUN, CTRL_RESTART, CTRL_STATUS, CTRL_FIFOS, CTRL_OVF, CTRL_ID, CTRL_FLAGS, CTRL_FLAGS_CLR = range(0x310, 0x318)
FIFO = 0x300


class Metronome:
    def __init__(self, xfer):
        self.xfer = xfer
        self.enabled = 0

    def write(self, addr, data):
        self.xfer(bytes([0x80 | addr >> 8, addr & 255]) + bytes(data))

    def read(self, addr, n=1):
        return self.xfer(bytes([addr >> 8, addr & 255]) + bytes(n))[2:]

    def load(self, engine, image):
        """Stop the engine, load an image from mtrasm.Program.image(), and rewind it."""
        self.stop(engine)
        for addr, data in image:
            self.write(addr, data)
        self.write(CTRL_RESTART, [1 << engine])

    def start(self, engine):
        self.enabled |= 1 << engine
        self.write(CTRL_RUN, [self.enabled])

    def stop(self, engine):
        self.enabled &= ~(1 << engine)
        self.write(CTRL_RUN, [self.enabled])

    def send(self, engine, data):
        self.write(FIFO + engine, data)

    def rx_ready(self, engine):
        return bool(self.read(CTRL_FIFOS)[0] >> (4 + engine) & 1)

    def recv(self, engine, limit=16):
        out = bytearray()
        while len(out) < limit and self.rx_ready(engine):
            out += self.read(FIFO + engine)
        return bytes(out)

    def late(self, engine):
        return bool(self.read(CTRL_STATUS)[0] >> engine & 1)

    def raise_flag(self, n):
        self.write(CTRL_FLAGS, [1 << n])

    def clear_flag(self, n):
        self.write(CTRL_FLAGS_CLR, [1 << n])
