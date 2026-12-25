#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
# SPDX-License-Identifier: Apache-2.0
"""Metronome assembler and timing-contract checker. Author: Nihar Mahesh Jani.

    python3 sw/mtrasm.py programs/uart_tx.mtr            # assemble and prove the timing
    python3 sw/mtrasm.py programs/uart_tx.mtr --hex      # also print the load image
"""
import argparse
import sys

# name: (length of CRC field, reflected polynomial, start value, invert on the wire, good residue)
CRCS = {
    "parity": (1, 0x1, 0, 0, 0),
    "usb5": (5, 0x14, 0x1F, 1, 0x06),
    "maxim8": (8, 0x8C, 0, 0, 0),
    "can15": (15, 0x4CD1, 0, 0, 0),
    "usb16": (16, 0xA001, 0xFFFF, 1, 0xB001),
    "eth32": (32, 0xEDB88320, 0xFFFFFFFF, 1, 0xDEBB20E3),
}
JMPA = ["always", "x--", "y--", "pin", "!pin", "z", "!z", "tx"]
JMPB = ["crcok", "!crcok", "se0", "late", "x==0", "stufferr", "flag0", "flag1"]
WAITS = ["low", "high", "rise", "fall", "edge"]
SYS = dict(nop=0, pull=1, push=2, crcinit=6, sync=7, setp=8, stuff=9, irq=10, linereset=12)
MOVS = {("x", "isr"): 3, ("osr", "x"): 4, ("isr", "tl"): 5, ("isr", "th"): 5,
        ("x", "y"): 11, ("y", "isr"): 13}


class AsmError(Exception):
    pass


class Program:
    def __init__(self, text, name="program", engine=0):
        self.name, self.words, self.lines = name, [], []
        self.size = 64 if engine == 0 else 32
        self.clock = 60e6
        self.cfg = dict(msb_first=0, autopull=0, autopush=0, od=0, line=0, stuff_en=0, stuff_same=0,
                        stuff_len=0, crc_inv=0, side_od=0, resync_en=0, jmp_pin=0, side_pin=0,
                        resync_pin=0, crc_len=0, period=256, poly=0, crc_init=0, residue=0)
        self.pins = {f"uio{i}": i for i in range(8)}
        self.pins.update({f"uo{i}": 8 + i for i in range(7)})
        self.pins.update({f"ui{i}": 16 + i for i in range(8)})
        self.labels = {}
        self._assemble(text)

    # ---- parsing: I read all labels first, then encode, so forward jumps just work ----
    def pin(self, token):
        if token not in self.pins:
            raise AsmError(f"unknown pin '{token}'")
        return self.pins[token]

    def _directive(self, key, args):
        c = self.cfg
        if key == ".pin":
            self.pins[args[0]] = self.pin(args[1])
        elif key == ".clock":
            self.clock = float(args[0])
        elif key in (".beat", ".beat_cycles"):
            cycles = float(args[0]) if key == ".beat_cycles" else self.clock / float(args[0])
            c["period"] = round(cycles * 256)
            if not 256 <= c["period"] < 1 << 24:
                raise AsmError("beat must be between 1 and 65535 clock cycles")
        elif key == ".shift":
            c["msb_first"] = {"msb": 1, "lsb": 0}[args[0]]
        elif key in (".autopull", ".autopush", ".od"):
            c[key[1:]] = 1
        elif key == ".line":
            c["line"] = {"nrz": 0, "nrzi": 1, "manchester": 2}[args[0]]
        elif key == ".stuff":
            c.update(stuff_en=1, stuff_same={"ones": 0, "same": 1}[args[0]], stuff_len=int(args[1]))
        elif key == ".crc":
            n, poly, init, inv, res = CRCS[args[0]]
            c.update(crc_len=n, poly=poly, crc_init=init, crc_inv=inv, residue=res)
        elif key == ".jmppin":
            c["jmp_pin"] = self.pin(args[0])
        elif key == ".sidepin":
            c.update(side_pin=self.pin(args[0]), side_od=int(args[1:] == ["od"]))
        elif key == ".resync":
            c.update(resync_en=1, resync_pin=self.pin(args[0]))
        else:
            raise AsmError(f"unknown directive {key}")

    def _assemble(self, text):
        todo = []
        for number, raw in enumerate(text.splitlines(), 1):
            line = raw.split(";")[0].strip().lower().replace(",", " ")
            try:
                while ":" in line:
                    label, line = line.split(":", 1)
                    self.labels[label.strip()] = len(todo)
                    line = line.strip()
                if not line:
                    continue
                tok = line.split()
                if tok[0].startswith("."):
                    self._directive(tok[0], tok[1:])
                else:
                    todo.append((number, tok))
            except (AsmError, KeyError, ValueError, IndexError) as e:
                raise AsmError(f"{self.name}:{number}: {e}") from None
        if len(todo) > self.size:
            raise AsmError(f"{self.name}: {len(todo)} instructions, engine holds {self.size}")
        for number, tok in todo:
            try:
                self.words.append(self._encode(tok))
                self.lines.append(number)
            except (AsmError, KeyError, ValueError, IndexError) as e:
                raise AsmError(f"{self.name}:{number}: {e}") from None

    def _encode(self, tok):
        word = 0
        if "side" in tok:
            i = tok.index("side")
            word |= 0x400 | (int(tok[i + 1]) & 1) << 9
            tok = tok[:i] + tok[i + 2:]
        if "beat" in tok:
            word |= 0x800
            tok = [t for t in tok if t != "beat"]
        op, a = tok[0], tok[1:]
        num = lambda s, lim=256: self._range(int(s, 0), lim)
        if op == "jmp":
            cond, label = (a[0], a[1]) if len(a) == 2 else ("always", a[0])
            table, code = (JMPA, 0x0000) if cond in JMPA else (JMPB, 0x1000)
            if cond not in table or label not in self.labels:
                raise AsmError(f"bad jump '{cond} {label}'")
            return word | code | table.index(cond) << 6 | self.labels[label]
        if op == "wait":
            if a[0] == "ticks":
                if not 1 <= int(a[1]) <= 63:
                    raise AsmError("wait ticks takes 1..63")
                return word | 0x2000 | 5 << 6 | int(a[1])
            if a[0] == "flag":
                return word | 0x2000 | 6 << 6 | num(a[1], 4)
            return word | 0x2000 | WAITS.index(a[0]) << 6 | self.pin(a[1])
        if op in ("out", "in", "outcrc"):
            arg = self.pin(a[0])
            for extra in a[1:]:
                if extra in ("8", "7"):
                    arg |= (1 if extra == "8" else 3) << 7
                elif extra == "+crc":
                    arg |= 1 << 5
                elif (extra == "diff" and op != "in") or (extra == "eop" and op == "in"):
                    arg |= 1 << 6
                elif extra != "1":
                    raise AsmError(f"bad modifier '{extra}'")
            if op == "outcrc":
                arg |= 2 << 7
            return word | (0x4000 if op == "in" else 0x3000) | arg
        if op == "set":
            mode = {"": 0, "diff": 1, "both": 2, "od": 3}[a[2] if len(a) > 2 else ""]
            return word | 0x5000 | mode << 6 | num(a[1], 2) << 5 | self.pin(a[0])
        if op in ("ldx", "ldy", "ldo"):
            return word | {"ldx": 0x6000, "ldy": 0x7000, "ldo": 0x8000}[op] | num(a[0])
        if op in ("cmp", "cmpm"):
            return word | 0x9000 | (0x100 if op == "cmpm" else 0) | num(a[0])
        if op == "meas":
            if word & 0x800:
                raise AsmError("meas ends when the pin changes, so it cannot be 'beat'")
            return word | 0xB000 | {"low": 0, "high": 1}[a[0]] << 5 | self.pin(a[1])
        if op == "mov":
            return word | 0xA000 | MOVS[(a[0], a[1])] << 5 | (a[1] == "th")
        param = 0
        if op == "sync":
            param = int(a == ["half"])
        elif op == "stuff":
            param = {"on": 1, "off": 0}[a[0]]
        elif op in ("irq", "linereset"):
            param = num(a[0], 4)
        return word | 0xA000 | SYS[op] << 5 | param

    @staticmethod
    def _range(value, limit):
        if not 0 <= value < limit:
            raise AsmError(f"{value} is out of range")
        return value

    # ---- the timing contract ----
    def budget(self):
        """Free cycles allowed between two on-beat instructions."""
        beat = self.cfg["period"] >> 8
        return (beat // 2 if self.cfg["resync_en"] else beat) - 1

    def check_contract(self):
        """Walk every path. Return (worst free cycles seen, offending line numbers).

        State is (pc, free cycles since the last beat); None means not on the beat yet,
        which is true at reset and after any instruction that waits for the outside world.
        """
        budget, worst, bad = self.budget(), 0, set()
        seen, todo = set(), [(0, None)]
        while todo:
            pc, free = todo.pop()
            if (pc, free) in seen or pc >= len(self.words):
                continue
            seen.add((pc, free))
            w = self.words[pc]
            op, onbeat, arg = w >> 12, w >> 11 & 1, w & 0x1FF
            kind, sub = arg >> 6, arg >> 5
            wait_ticks = op == 2 and kind == 5
            if op == 11 or (op == 10 and sub in (7, 8)):  # meas, sync, setp: new anchor
                after = None
            elif onbeat or wait_ticks:
                after = 0
            elif op == 2:  # waiting on the outside world also drops the anchor
                after = None
            else:
                cost = 1
                if op in (3, 4):  # an off-beat multi-bit shift takes one cycle per wire bit
                    cost = {0: 1, 1: 8, 2: self.cfg["crc_len"], 3: 7}[arg >> 7]
                    if self.cfg["stuff_len"]:  # worst case: stuffed bits take cycles too
                        cost += cost // self.cfg["stuff_len"] + 1
                    cost *= 2 if self.cfg["line"] == 2 and op == 3 else 1
                after = None if free is None else free + cost
                if after is not None:
                    worst = max(worst, after)
                    if after > budget:
                        bad.add(self.lines[pc])
                        continue
            if op in (0, 1):
                cond = (op, kind)
                todo.append((arg & 63, after))
                if cond != (0, 0):
                    todo.append((pc + 1, after))
            else:
                todo.append(((pc + 1) % self.size, after))
        return worst, sorted(bad)

    # ---- load image ----
    def image(self, engine):
        """SPI writes, as (address, bytes) pairs, that put this program into an engine."""
        # Settings travel with the code, so a .mtr file is the whole protocol.
        c = self.cfg
        regs = bytearray(24)
        regs[0] = (c["msb_first"] | c["autopull"] << 1 | c["autopush"] << 2 | c["od"] << 3 |
                   c["line"] << 4 | c["stuff_en"] << 6 | c["stuff_same"] << 7)
        regs[1] = c["resync_en"] << 7 | c["side_od"] << 6 | c["crc_inv"] << 5 | c["stuff_len"]
        regs[2:6] = bytes([c["jmp_pin"], c["side_pin"], c["resync_pin"], c["crc_len"]])
        regs[6:9] = c["period"].to_bytes(3, "little")
        for base, key in ((12, "poly"), (16, "crc_init"), (20, "residue")):
            regs[base:base + 4] = c[key].to_bytes(4, "little")
        code = b"".join(w.to_bytes(2, "little") for w in self.words)
        return [(0x200 + 0x20 * engine, bytes(regs)), (0x80 * engine, code)]


def load(path, engine=0):
    with open(path) as f:
        return Program(f.read(), path, engine)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("source", nargs="+")
    ap.add_argument("--engine", type=int, default=0, choices=range(4))
    ap.add_argument("--hex", action="store_true")
    args = ap.parse_args()
    failed = False
    for path in args.source:
        try:
            prog = load(path, args.engine)
        except AsmError as e:
            sys.exit(str(e))
        worst, bad = prog.check_contract()
        status = "PROVEN" if not bad else "BROKEN at line " + ", ".join(map(str, bad))
        if any(w >> 11 & 1 or (w >> 12 == 2 and w >> 6 & 7 == 5) for w in prog.words):
            detail = f"worst {worst} free cycles, budget {prog.budget()} -> timing {status}"
        else:
            detail = "no beats used (paced by the other device)"
        print(f"{path}: {len(prog.words)}/{prog.size} words, {detail}")
        failed |= bool(bad)
        if args.hex:
            for addr, data in prog.image(args.engine):
                print(f"  @{addr:04x} {data.hex()}")
    sys.exit(int(failed))


if __name__ == "__main__":
    main()
