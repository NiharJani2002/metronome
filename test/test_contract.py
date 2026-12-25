# SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
# SPDX-License-Identifier: Apache-2.0
"""Is the assembler's promise true? Fuzz the checker against the model. Author: Nihar Mahesh Jani.

Run with: pytest test/test_contract.py
"""
import glob
import os
import random
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "sw"))
import mtrasm  # noqa: E402
from golden import Engine  # noqa: E402


def model_for(prog):
    cfg = {k: v for k, v in prog.cfg.items()}
    return Engine(aw=6 if prog.size == 64 else 5, **cfg)


def test_every_shipped_program_keeps_its_contract():
    paths = glob.glob(os.path.join(ROOT, "programs", "*.mtr"))
    assert len(paths) >= 17
    for path in paths:
        prog = mtrasm.load(path, 0)
        assert not prog.check_contract()[1], path


def random_word(rng):
    op = rng.choice([0, 1, 2, 3, 3, 4, 4, 5, 5, 6, 7, 8, 9, 10, 10, 11])
    onbeat = int(rng.random() < 0.55)
    arg = rng.getrandbits(9)
    if op in (0, 1):
        arg = (arg & ~63) | rng.randrange(12)
    if op in (2, 3, 4, 11):
        arg = (arg & ~31) | rng.choice([0, 1, 16, 17])
    if op == 2 and arg >> 6 == 5:
        arg = (5 << 6) | rng.randrange(1, 4)
    if op == 10:  # everything except SETP, whose new rate the checker cannot know
        arg = rng.choice([0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13]) << 5 | rng.getrandbits(1)
    return op << 12 | onbeat << 11 | rng.choice([0, 0, 2, 3]) << 9 | arg


def test_proven_programs_are_never_late():
    rng = random.Random(2027)
    proven = rejected = rejected_and_late = 0
    for trial in range(4000):
        prog = mtrasm.Program("", "fuzz", engine=1)
        prog.words = [random_word(rng) for _ in range(12)] + [0x0000]  # ends in jmp 0
        prog.lines = list(range(len(prog.words)))
        prog.cfg.update(period=rng.randrange(2 * 256, 40 * 256), msb_first=rng.getrandbits(1),
                        autopull=rng.getrandbits(1), line=rng.randrange(3), stuff_en=rng.getrandbits(1),
                        stuff_same=rng.getrandbits(1), stuff_len=rng.choice([0, 3, 5]), crc_len=8,
                        resync_en=int(rng.random() < 0.15), resync_pin=16)
        if not prog.cfg["stuff_len"]:
            prog.cfg["stuff_en"] = 0
        bad = prog.check_contract()[1]
        model, pins = model_for(prog), 0
        for _ in range(600):
            previous = pins
            if rng.random() < 0.3:
                pins ^= 1 << rng.choice([0, 1, 16, 17])
            model.step(prog.words[model.pc] if model.pc < len(prog.words) else 0, pins, previous,
                       tx_head=rng.getrandbits(8), tx_empty=0, rx_full=0, flags=rng.getrandbits(4))
        if bad:
            rejected += 1
            rejected_and_late += model.late
        else:
            proven += 1
            assert not model.late, f"trial {trial}: proven program missed a beat: {[hex(w) for w in prog.words]}"
    print(f"\nproven={proven} (none late), rejected={rejected}, of which actually late={rejected_and_late}")
    assert proven > 500 and rejected_and_late > 100


def test_link_pulse_spacing():
    prog = mtrasm.load(os.path.join(ROOT, "programs", "eth_link_pulse.mtr"), 1)
    model, rises, level, pins = model_for(prog), [], 0, 0
    for cycle in range(2_100_000):
        out = model.step(prog.words[model.pc], pins, pins)
        if out["wm"] & 0x100:
            new = (out["wv"] >> 8) & 1
            if new and not level:
                rises.append(cycle)
            level = new
        if len(rises) == 2:
            break
    gap_ms = (rises[1] - rises[0]) / 60e3
    assert 8 <= gap_ms <= 24, gap_ms
    assert not model.late
