#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
# SPDX-License-Identifier: Apache-2.0
"""Would the v2 tests notice if the new parts were wrong? Works on a throwaway copy of the repo."""
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
MUTANTS = [  # (file, original, broken, what breaks)
    ("v2/src/project_v2.v", "load ? waddr[EAW:1] : pc_next", "load ? waddr[EAW:1] : pc", "SRAM addressed one cycle late"),
    ("v2/src/project_v2.v", "wire load = wr_word && !run_en[e];", "wire load = wr_word;", "loads steal fetches"),
    ("v2/src/project_v2.v", "{bank[e][7-EAW:0],", "{{(8-EAW){1'b0}},", "bank select ignored"),
    ("v2/src/project_v2.v", "e == 0 ? RX0_AW : RX_AW", "RX_AW", "shallow Ethernet receive FIFO"),
    ("v2/programs/usb_ls_dev_ack.mtr", "set dp 1 od beat", "nop beat", "D+ never released"),
    ("v2/programs/usb_ls_dev_ack.mtr", "wait ticks 1", "wait ticks 8", "handshake too late"),
    ("v2/programs/eth_10base_t_rx.mtr", "jmp !pin hunt          ; two", "jmp !z hunt          ; two", "wrong frame-start detector"),
]


def main():
    survivors = 0
    only = [int(a) for a in sys.argv[1:]]  # optional: run just these numbers
    chosen = [MUTANTS[i] for i in only] if only else MUTANTS
    for name, old, new, what in chosen:
        with tempfile.TemporaryDirectory() as tmp:
            copy = pathlib.Path(tmp) / "repo"
            shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns("build", "sim_build", "__pycache__", "pdk"))
            path = copy / name
            text = path.read_text()
            assert text.count(old) == 1, f"mutant no longer matches: {what}"
            path.write_text(text.replace(old, new))
            done = subprocess.run(["make", "SRAM=1"], cwd=copy / "v2/test", capture_output=True, text=True)
            assert "TESTS=" in done.stdout, done.stdout[-1500:] + done.stderr[-1500:]
            killed = "FAIL=0" not in done.stdout
            survivors += not killed
            print(f"{'killed  ' if killed else 'SURVIVED'} {what}", flush=True)
    print(f"{len(chosen) - survivors}/{len(chosen)} mutants killed")
    sys.exit(bool(survivors))


if __name__ == "__main__":
    main()
