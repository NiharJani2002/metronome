#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
# SPDX-License-Identifier: Apache-2.0
"""Mutation testing: would my tests notice if the chip were wrong? Author: Nihar Mahesh Jani.

    python3 tools/mutate.py            # all mutants
    python3 tools/mutate.py 0 8        # a slice, for short CI slots
"""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
MUTANTS = [  # (file, original text, broken text, what breaks)
    ("mtr_engine.v", "wire pend_next = stuff_en && (stuff_len != 3'd0) && (run_next == stuff_len);", "wire pend_next = 1'b0;", "forget a trailing stuff bit"),
    ("mtr_engine.v", "((c[0] ^ b) ? p : 32'd0)", "(c[0] ? p : 32'd0)", "CRC ignores the data"),
    ("mtr_engine.v", "(wire_bit ? tx_level : ~tx_level)", "(wire_bit ? ~tx_level : tx_level)", "NRZI polarity"),
    ("mtr_engine.v", "manch            ? ~wire_bit : wire_bit;", "manch            ? wire_bit : wire_bit;", "Manchester first half"),
    ("mtr_engine.v", "(cnt_next >= nbits) && !pend_next", "(cnt_next > nbits) && !pend_next", "shift one bit too many"),
    ("mtr_engine.v", "wire miss     = run && tick && armed && !ext_wait && !consumed;", "wire miss     = 1'b0;", "never report a missed beat"),
    ("mtr_engine.v", "(onbeat && step && op != OP_MEAS)", "(onbeat && step)", "the real MEAS bug my fuzzer found"),
    ("mtr_engine.v", "!pin_now && !p32[pin_hi]", "!pin_now", "SE0 detection looks at one line"),
    ("mtr_engine.v", "x != 8'd0) x <= x - 8'd1;", "x != 8'd0) x <= x - 8'd2;", "loop counter step"),
    ("mtr_engine.v", "val = v ? a : b;", "val = v ? b : a;", "differential pair swapped"),
    ("mtr_engine.v", "(isr_n == 3'd7)", "(isr_n == 3'd6)", "autopush after seven bits"),
    ("mtr_engine.v", ".load_half(edge_resync | (do_sync & arg[0])),", ".load_half(do_sync & arg[0]),", "no clock recovery"),
    ("mtr_engine.v", "if (kind == 3'd2 && y != 8'd0) y <= y - 8'd1;", "if (kind == 3'd2 && y != 8'd0) y <= y;", "Y never counts down"),
    ("mtr_engine.v", "3'd2:    wait_cond = pin_now & ~pin_was;", "3'd2:    wait_cond = pin_now;", "rising edge becomes level"),
    ("mtr_timebase.v", "{1'b0, p[23:1]};", "p;", "half-beat sync is a full beat"),
    ("mtr_timebase.v", "acc <= tick ? diff[23:0] : accn[23:0];", "acc <= tick ? 24'd0 : accn[23:0];", "fractional remainder lost"),
    ("mtr_fifo.v", "wire do_push = push & ~full;", "wire do_push = push;", "FIFO overflows"),
    ("mtr_spi.v", "~is_wr & (nbit == 3'd0);", "(nbit == 3'd0);", "a host write also pops the RX FIFO"),
    ("project.v", "val_n = (val_n & ~wm[i]) | wv[i];", "val_n = val_n | wv[i];", "pins can never go low again"),
    ("project.v", "fclr[0] | fclr[1] | fclr[2] | fclr[3] | host_clr", "host_clr", "engines cannot consume flags"),
    ("project.v", "assign uio_oe  = oe_q;", "assign uio_oe  = 8'hFF;", "open drain drives high"),
]


def passes(folder, *extra):
    done = subprocess.run(["make", *extra], cwd=ROOT / folder, capture_output=True, text=True, timeout=600)
    if "TESTS=" not in done.stdout:
        raise RuntimeError("mutant did not compile:\n" + done.stdout[-1500:] + done.stderr[-1500:])
    return "FAIL=0" in done.stdout


def main():
    first, last = (int(a) for a in sys.argv[1:3]) if len(sys.argv) > 2 else (0, len(MUTANTS))
    survivors = []
    for number, (name, old, new, what) in list(enumerate(MUTANTS))[first:last]:
        path = ROOT / "src" / name
        original = path.read_text()
        assert original.count(old) == 1, f"mutant {number} no longer matches {name}"
        path.write_text(original.replace(old, new))
        try:
            by = None
            if name in ("mtr_engine.v", "mtr_timebase.v") and not passes("test/engine", "RUNS=150"):
                by = "lockstep fuzz"
            elif not passes("test"):
                by = "chip tests"
        finally:
            path.write_text(original)
        print(f"{number:2d} {'killed by ' + by if by else 'SURVIVED':24s} {what}", flush=True)
        if not by:
            survivors.append(what)
    print(f"{min(last, len(MUTANTS)) - first - len(survivors)}/{min(last, len(MUTANTS)) - first} mutants killed")
    sys.exit(bool(survivors))


if __name__ == "__main__":
    main()
