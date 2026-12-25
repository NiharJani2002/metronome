# SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
# SPDX-License-Identifier: Apache-2.0
"""Cycle-accurate reference model of one engine. Author: Nihar Mahesh Jani.

I wrote this from docs/ISA.md and compare it against the RTL every cycle (test/engine).
"""

JMPA, JMPB, WAIT, OUT, IN, SET, LDX, LDY, LDO, CMP, SYS, MEAS = range(12)
PULL, PUSH, MOVXI, MOVOX, MOVIT, CRCINIT, SYNC, SETP, STUFF, IRQ, MOVXY, LINE, MOVYI = range(1, 14)
NRZ, NRZI, MANCH = 0, 1, 2

CONFIG_DEFAULTS = dict(
    msb_first=0, autopull=0, autopush=0, od=0, line=NRZ, stuff_en=0, stuff_same=0,
    stuff_len=0, crc_inv=0, side_od=0, resync_en=0, jmp_pin=0, side_pin=0, resync_pin=0,
    crc_len=0, period=256, poly=0, crc_init=0, residue=0,
)


def bit(word, i):
    return (word >> i) & 1 if i < 24 else 0


def drive(pin, v, mode):
    """Return (mask, value, oe_mask, oe) for one pin write."""
    a = (1 << pin) & 0xFFFF
    b = (a << 1) & 0xFFFF if mode in (1, 2) else 0
    m = a | b
    if mode == 0:
        val = a if v else 0
    elif mode == 1:
        val = a if v else b
    elif mode == 2:
        val = m if v else 0
    else:
        val = a & 0xFF00 if v else 0
    oe = 0 if (mode == 3 and v) else m & 0xFF
    return m, val, m & 0xFF, oe


class Engine:
    def __init__(self, aw=5, **cfg):
        self.mask = (1 << aw) - 1
        self.cfg = dict(CONFIG_DEFAULTS, **cfg)
        self.restart()
        self.acc = 0

    def restart(self):
        self.pc = self.x = self.y = self.osr = self.isr = 0
        self.osr_n = self.isr_n = self.run_len = self.crc = self.t = self.cnt = 0
        self.z = self.cur_bit = self.tx_level = self.rx_prev = self.mphase = 0
        self.last_bit = 1
        self.armed = self.measuring = self.late = self.stuff_err = self.rx_ovf = 0
        self.acc = 0

    def step(self, instr, pins, pins_d, tx_head=0, tx_empty=1, rx_full=0, flags=0):
        """Advance one clock. Returns the combinational outputs of this cycle."""
        c = self.cfg
        op, onbeat = instr >> 12, (instr >> 11) & 1
        side_en, side_v = (instr >> 10) & 1, (instr >> 9) & 1
        arg = instr & 0x1FF
        sub, kind, pin = arg >> 5, arg >> 6, arg & 31
        now, was = bit(pins, pin), bit(pins_d, pin)
        flag = lambda b: (arg >> b) & 1

        # Timebase first, because a beat instruction can only move in a cycle where it ticks.
        p = c["period"] if c["period"] >> 8 else 256
        tick = int(self.acc + 256 >= p)
        beat_ok = (not onbeat) or tick
        wait_ticks = op == WAIT and kind == 5
        ticks_done = tick and self.cnt + 1 >= (arg & 63)

        # bit pipeline
        code = arg >> 7
        nbits = {0: 1, 1: 8, 2: c["crc_len"], 3: 7}[code]
        manch = c["line"] == MANCH
        half2 = op == OUT and self.mphase
        pend = c["stuff_en"] and c["stuff_len"] and self.run_len == c["stuff_len"]
        src_crc = op == OUT and code == 2
        refill = c["autopull"] and self.osr_n == 0
        need = op == OUT and not half2 and not pend and not src_crc
        starve = need and refill and tx_empty
        src = tx_head if refill else self.osr
        if src_crc:
            data = (self.crc & 1) ^ c["crc_inv"]
        else:
            data = (src >> 7) & 1 if c["msb_first"] else src & 1
        wbit = (self.last_bit ^ 1) if pend else data
        if half2:
            level = self.cur_bit
        elif c["line"] == NRZI:
            level = self.tx_level if wbit else self.tx_level ^ 1
        elif manch:
            level = wbit ^ 1
        else:
            level = wbit
        inbit = int(not (now ^ self.rx_prev)) if c["line"] == NRZI else now
        eop = op == IN and flag(6) and not now and not bit(pins, (pin + 1) & 31)
        isr_next = (((self.isr << 1) | inbit) & 0xFF) if c["msb_first"] else ((inbit << 7) | (self.isr >> 1))
        xbit = inbit if op == IN else wbit
        if pend:
            run_next = c["stuff_same"]
        elif c["stuff_same"]:
            run_next = (self.run_len + 1) & 7 if xbit == self.last_bit else 1
        else:
            run_next = (self.run_len + 1) & 7 if xbit else 0
        cnt_next = self.cnt if pend else (self.cnt + 1) & 63
        pend_next = c["stuff_en"] and c["stuff_len"] and run_next == c["stuff_len"]
        last = cnt_next >= nbits and not pend_next
        out_done = (self.mphase and self.cnt >= nbits and not pend) if manch else last

        # Can this instruction finish a step in this cycle, or must I hold it?
        if op == WAIT:
            prev_ok = {0: not now, 1: now, 2: now and not was, 3: was and not now,
                       4: now ^ was, 6: (flags >> (arg & 3)) & 1}.get(kind, 1)
            ready = ticks_done if wait_ticks else (prev_ok and beat_ok)
        elif op == OUT:
            ready = beat_ok and not starve
        elif op == SYS:
            ready = beat_ok and not (sub == PULL and tx_empty) and not (sub == PUSH and rx_full)
        elif op == MEAS:
            ready = self.measuring and now != flag(5)
        else:
            ready = beat_ok
        step = int(bool(ready))
        retire = int(step and (out_done if op == OUT else (eop or last) if op == IN else True))

        # jumps
        jp, jp1 = bit(pins, c["jmp_pin"]), bit(pins, (c["jmp_pin"] + 1) & 31)
        taken = 0
        if op == JMPA:
            taken = [1, self.x != 0, self.y != 0, jp, not jp, self.z, not self.z, not tx_empty][kind]
        elif op == JMPB:
            taken = [self.crc == c["residue"], self.crc != c["residue"], not jp and not jp1,
                     self.late, self.x == 0, self.stuff_err, flags & 1, (flags >> 1) & 1][kind]

        # Everything combinational that the RTL drives, so I can compare it before the clock edge.
        fset = fclr = 0
        if step and op == SYS and sub == IRQ:
            fset |= 1 << (arg & 3)
        if step and op == WAIT and kind == 6:
            fclr |= 1 << (arg & 3)
        if step and op == JMPB and kind == 6:
            fclr |= 1
        if step and op == JMPB and kind == 7:
            fclr |= 2
        md = (0, 0, 0, 0)
        if step and op in (OUT, SET):
            mode = (arg >> 6) & 3 if op == SET else (1 if flag(6) else 3 if c["od"] else 0)
            md = drive(pin, level if op == OUT else flag(5), mode)
        sd = drive(c["side_pin"], side_v, 3 if c["side_od"] else 0) if retire and side_en else (0, 0, 0, 0)
        take = step and op == IN and not eop and not pend
        auto_push = take and c["autopush"] and self.isr_n == 7
        out = dict(
            wm=sd[0] | md[0], wv=(sd[1] & ~md[0]) | md[1], om=sd[2] | md[2], ov=(sd[3] & ~md[2]) | md[3],
            tx_pop=int(bool((step and need and refill) or (step and op == SYS and sub == PULL))),
            rx_push=int(bool(auto_push or (step and op == SYS and sub == PUSH))),
            rx_data=self.isr if op == SYS else isr_next,
            flag_set=fset, flag_clr=fclr,
        )

        # From here on I only compute next state; nothing changes until the end.
        ext_wait = (op == WAIT and not wait_ticks) or op == MEAS or (
            op == SYS and ((sub == PULL and tx_empty) or (sub == PUSH and rx_full)))
        consumed = wait_ticks or (onbeat and step)
        miss = tick and self.armed and not ext_wait and not consumed
        nxt = {}
        nxt["late"] = int(bool(miss or self.late))
        nxt["rx_ovf"] = int(bool((auto_push and rx_full) or self.rx_ovf))
        nxt["stuff_err"] = int(bool((step and op == IN and not eop and pend and inbit == self.last_bit) or self.stuff_err))
        if step and op == SYS and sub in (SYNC, SETP):
            nxt["armed"] = 0
        elif tick and ((onbeat and step and op != MEAS) or wait_ticks):
            nxt["armed"] = 1
        elif ext_wait:
            nxt["armed"] = 0
        if wait_ticks and tick:
            nxt["cnt"] = 0 if ticks_done else (self.cnt + 1) & 63
        if op == MEAS:
            if not self.measuring:
                if now == flag(5) and was != flag(5):
                    nxt["measuring"], nxt["t"] = 1, 1
            elif now == flag(5):
                nxt["t"] = min(self.t + 1, 0xFFFF)
            else:
                nxt["measuring"] = 0

        crc_step = lambda b: (self.crc >> 1) ^ (c["poly"] if (self.crc ^ b) & 1 else 0)
        new_period = None
        if step:
            if op == JMPA:
                if kind == 1 and self.x:
                    nxt["x"] = self.x - 1
                if kind == 2 and self.y:
                    nxt["y"] = self.y - 1
            elif op == OUT:
                nxt["mphase"] = int(manch and not self.mphase)
                nxt["tx_level"] = level
                if not half2:
                    nxt["cur_bit"] = wbit
                    if c["stuff_en"]:
                        nxt["run_len"], nxt["last_bit"] = run_next, wbit
                    if not pend:
                        if src_crc:
                            nxt["crc"] = self.crc >> 1
                        else:
                            nxt["osr"] = (src << 1) & 0xFF if c["msb_first"] else src >> 1
                            nxt["osr_n"] = 7 if refill else max(self.osr_n - 1, 0)
                            if flag(5):
                                nxt["crc"] = crc_step(data)
                if retire:
                    nxt["cnt"] = 0
                elif not half2:
                    nxt["cnt"] = cnt_next
            elif op == IN:
                nxt["rx_prev"] = now
                if not eop:
                    if c["stuff_en"]:
                        nxt["run_len"], nxt["last_bit"] = run_next, inbit
                    if not pend:
                        nxt["isr"], nxt["isr_n"] = isr_next, (self.isr_n + 1) & 7
                        if flag(5):
                            nxt["crc"] = crc_step(inbit)
                if flag(6) and retire:
                    nxt["z"] = int(eop)
                nxt["cnt"] = 0 if retire else cnt_next
            elif op == LDX:
                nxt["x"] = arg & 255
            elif op == LDY:
                nxt["y"] = arg & 255
            elif op == LDO:
                nxt["osr"], nxt["osr_n"] = arg & 255, 8
            elif op == CMP:
                nxt["z"] = int(((self.isr & self.y) if arg >> 8 else self.isr) == arg & 255)
            elif op == SYS:
                if sub == PULL:
                    nxt["osr"], nxt["osr_n"] = tx_head, 8
                elif sub == PUSH:
                    nxt["isr_n"] = 0
                elif sub == MOVXI:
                    nxt["x"] = self.isr
                elif sub == MOVOX:
                    nxt["osr"], nxt["osr_n"] = self.x, 8
                elif sub == MOVIT:
                    nxt["isr"] = (self.t >> 8) & 255 if arg & 1 else self.t & 255
                elif sub == CRCINIT:
                    nxt["crc"] = c["crc_init"]
                elif sub == SETP:
                    new_period = self.t << 8
                elif sub == STUFF:
                    nxt["run_len"] = 0
                elif sub == MOVXY:
                    nxt["x"] = self.y
                elif sub == LINE:
                    nxt.update(tx_level=arg & 1, rx_prev=arg & 1, run_len=0, last_bit=1, mphase=0)
                elif sub == MOVYI:
                    nxt["y"] = self.isr
        if retire:
            jumping = op in (JMPA, JMPB) and taken
            nxt["pc"] = (arg & 63 if jumping else self.pc + 1) & self.mask

        # timebase
        full = step and op == SYS and (sub == SETP or (sub == SYNC and not arg & 1))
        half = (c["resync_en"] and bit(pins, c["resync_pin"]) ^ bit(pins_d, c["resync_pin"])) or (
            step and op == SYS and sub == SYNC and arg & 1)
        if full:
            self.acc = 0
        elif half:
            self.acc = p >> 1
        else:
            self.acc = self.acc + 256 - p if tick else self.acc + 256
        if step and op == SYS and sub == STUFF:
            c["stuff_en"] = arg & 1
        if new_period is not None:
            c["period"] = new_period
        for k, v in nxt.items():
            setattr(self, k, v)
        return out
