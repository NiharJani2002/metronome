#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
# SPDX-License-Identifier: Apache-2.0
"""Stricter timing checker: the rule that formal/contract_unbounded_top.v proves.

My first checker (sw/mtrasm.py) has two holes, both found while writing the unbounded proof:
it charged nothing for `sync`/`setp`, which can sit on a beat and swallow it, and it
under-counted stuffed shifts that are not on the beat. This version closes both.

    python3 v2/sw/contract.py programs/*.mtr v2/programs/*.mtr
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent.parent / "sw"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "sw"))
import mtrasm  # noqa: E402


class Program(mtrasm.Program):
    def shift_cost(self, op, arg):
        """Most cycles an off-beat shift can take, including every possible stuffed bit."""
        c = self.cfg
        n = {0: 1, 1: 8, 2: c["crc_len"], 3: 7}[arg >> 7]
        k = c["stuff_len"]
        if k and c["stuff_same"]:
            if k == 1:
                return 1 << 20  # every stuffed bit owes another one, so it never finishes
            n += (n - 1) // (k - 1) + 1  # the stuffed bit itself starts the next run
        elif k:
            n += n // k + 1
        return n * (2 if c["line"] == 2 and op == 3 else 1)

    def check_contract(self):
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
            ticks = op == 2 and kind == 5
            retime = op == 10 and sub in (7, 8)
            if op == 11 or (op == 2 and not ticks and not onbeat):
                after = None
            elif onbeat or ticks:
                after = None if retime else 0
            else:
                cost = self.shift_cost(op, arg) if op in (3, 4) else 1
                after = None if free is None else free + cost
                if after is not None:
                    worst = max(worst, after)
                    if after > budget:
                        bad.add(self.lines[pc])
                        continue
                if retime:
                    after = None
            if op in (0, 1):
                todo.append((arg & 63, after))
                if (op, kind) != (0, 0):
                    todo.append((pc + 1, after))
            else:
                todo.append(((pc + 1) % self.size, after))
        return worst, sorted(bad)


def load(path, engine=0):
    return Program(pathlib.Path(path).read_text(), str(path), engine)


def main():
    failed = False
    for path in sys.argv[1:]:
        prog = load(path)
        worst, bad = prog.check_contract()
        status = "BROKEN at line " + ", ".join(map(str, bad)) if bad else "PROVEN"
        print(f"{path}: {len(prog.words)} words, budget {prog.budget()}, worst {worst} -> {status}")
        failed |= bool(bad)
    sys.exit(int(failed))


if __name__ == "__main__":
    main()
