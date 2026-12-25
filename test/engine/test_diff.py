# SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
# SPDX-License-Identifier: Apache-2.0
"""Coverage-guided differential fuzzing: RTL engine vs golden model. Author: Nihar Mahesh Jani.

The idea follows DifuzzRTL: treat tuples of control state as coverage, and keep mutating
the programs that reached something new. Every output and register is compared every cycle.
"""
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from golden import CONFIG_DEFAULTS, Engine

STATE = ("pc x y osr isr osr_n isr_n run_len crc t cnt z last_bit cur_bit tx_level rx_prev "
         "mphase armed measuring late stuff_err rx_ovf").split()
OUTPUTS = "wm wv om ov tx_pop rx_push flag_set flag_clr".split()


def random_instr(rng):
    op = rng.choice([0, 0, 1, 2, 2, 3, 3, 3, 3, 4, 4, 4, 5, 6, 7, 8, 9, 10, 10, 10, 11])
    onbeat, side = int(rng.random() < 0.4), rng.choice([0, 0, 2, 3])
    arg = rng.getrandbits(9)
    if op in (3, 4, 5, 11) or (op == 2 and rng.random() < 0.9):
        arg = (arg & ~31) | rng.choice([0, 1, 2, 8, 9, 16, 17])  # pins that actually toggle
    if op == 2 and arg >> 6 == 5:
        arg = (5 << 6) | rng.randrange(1, 4)
    if op == 10:
        arg = (rng.randrange(0, 14) << 5) | rng.getrandbits(3)
    return (op << 12) | (onbeat << 11) | (side << 9) | arg


def random_config(rng):
    cfg = dict(CONFIG_DEFAULTS)
    for k in "msb_first autopull autopush od stuff_en stuff_same crc_inv side_od".split():
        cfg[k] = rng.getrandbits(1)
    cfg.update(line=rng.randrange(3), stuff_len=rng.randrange(1, 7), resync_en=int(rng.random() < 0.2),
               jmp_pin=rng.choice([0, 16]), side_pin=rng.choice([1, 9]), resync_pin=16,
               crc_len=rng.choice([1, 5, 8, 16, 32]), period=rng.choice([256, 384, 700, 1024, 2560]),
               poly=rng.getrandbits(32), crc_init=rng.getrandbits(32), residue=rng.choice([0, rng.getrandbits(32)]))
    return cfg


def config_bytes(c):
    out = [
        (0, c["msb_first"] | c["autopull"] << 1 | c["autopush"] << 2 | c["od"] << 3 |
         c["line"] << 4 | c["stuff_en"] << 6 | c["stuff_same"] << 7),
        (1, c["resync_en"] << 7 | c["side_od"] << 6 | c["crc_inv"] << 5 | c["stuff_len"]),
        (2, c["jmp_pin"]), (3, c["side_pin"]), (4, c["resync_pin"]), (5, c["crc_len"]),
    ]
    out += [(6 + i, c["period"] >> 8 * i & 255) for i in range(3)]
    for base, key in ((12, "poly"), (16, "crc_init"), (20, "residue")):
        out += [(base + i, c[key] >> 8 * i & 255) for i in range(4)]
    return out


async def run_program(dut, program, cfg, seed, cycles, coverage):
    rng = random.Random(seed)
    model = Engine(aw=5, **cfg)
    dut.rst_n.value = 0
    for name in "run restart tx_empty rx_full cfg_we clr_status instr pins pins_d tx_head cfg_data cfg_addr flags".split():
        getattr(dut, name).value = 0
    await Timer(1, unit="ns")
    dut.rst_n.value = 1
    for addr, data in config_bytes(cfg):
        await FallingEdge(dut.clk)
        dut.cfg_we.value, dut.cfg_addr.value, dut.cfg_data.value = 1, addr, data
    await FallingEdge(dut.clk)
    dut.cfg_we.value = 0
    pins = 0
    for cycle in range(cycles):
        pins_d = pins
        if rng.random() < 0.3:
            pins ^= 1 << rng.choice([0, 1, 2, 8, 9, 16, 17])
        inp = dict(instr=program[model.pc], pins=pins, pins_d=pins_d, tx_head=rng.getrandbits(8),
                   tx_empty=int(rng.random() < 0.2), rx_full=int(rng.random() < 0.1), flags=rng.getrandbits(4))
        dut.run.value = 1
        for k, v in inp.items():
            getattr(dut, k).value = v
        await ReadOnly()
        key = (inp["instr"] >> 12, model.mphase, model.armed, model.measuring, model.run_len,
               model.cfg["line"], inp["tx_empty"], (inp["instr"] >> 5) & 15 if inp["instr"] >> 12 == 10 else 0)
        coverage.add(key)
        exp = model.step(**inp)
        for name in OUTPUTS:
            got = int(getattr(dut, name).value)
            assert got == exp[name], f"seed {seed} cycle {cycle}: {name} rtl={got:#x} model={exp[name]:#x}"
        if exp["rx_push"]:
            assert int(dut.rx_data.value) == exp["rx_data"], f"seed {seed} cycle {cycle}: rx_data"
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        for name in STATE:
            got = int(getattr(dut.dut, name).value)
            assert got == getattr(model, name), (
                f"seed {seed} cycle {cycle} instr {inp['instr']:#06x}: {name} rtl={got:#x} model={getattr(model, name):#x}")
        await FallingEdge(dut.clk)


@cocotb.test()
async def lockstep_fuzz(dut):
    cocotb.start_soon(Clock(dut.clk, 16, unit="ns").start())
    rng = random.Random(int(os.getenv("SEED", "1")))
    runs, cycles = int(os.getenv("RUNS", "300")), int(os.getenv("CYCLES", "400"))
    corpus, coverage = [], set()
    for n in range(runs):
        if corpus and rng.random() < 0.6:
            program, cfg = rng.choice(corpus)
            program = list(program)
            for _ in range(rng.randrange(1, 6)):
                program[rng.randrange(32)] = random_instr(rng)
        else:
            program, cfg = [random_instr(rng) for _ in range(32)], random_config(rng)
        before = len(coverage)
        await run_program(dut, program, dict(cfg), rng.getrandbits(32), cycles, coverage)
        if len(coverage) > before:
            corpus.append((program, cfg))
    dut._log.info("programs=%d cycles=%d control-state tuples=%d corpus=%d",
                  runs, runs * cycles, len(coverage), len(corpus))
