#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
# SPDX-License-Identifier: Apache-2.0
"""Make v2 the chip that Tiny Tapeout builds. This DOES edit the entry files, so use a branch.

    git checkout -b v2
    python3 v2/tools/switch.py ff      # flip-flop program memory (the safer build)
    python3 v2/tools/switch.py sram    # IHP SRAM macros (experimental)
    git add -A && git commit -m "Build v2" && git push -u origin v2
"""
import json
import pathlib
import re
import shutil
import sys

V2 = pathlib.Path(__file__).resolve().parent.parent
ROOT = V2.parent

COMMON_SOURCES = ["mtr_timebase.v", "mtr_fifo.v", "mtr_spi.v"]

MAKEFILE = """# Written by v2/tools/switch.py ({mode}). Based on the Tiny Tapeout template Makefile.
SIM ?= icarus
FST ?= -fst
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(CURDIR)/../src
PROJECT_SOURCES = {sources}
{sram}
ifneq ($(GATES),yes)
SIM_BUILD = sim_build/rtl
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))
else
SIM_BUILD = sim_build/gl
COMPILE_ARGS += -DGL_TEST
PDK ?= ihp-sg13cmos5l
PDK_CELL_PREFIX = $(patsubst ihp-%,%,$(PDK))
PDK_LIBS_REF = $(PDK_ROOT)/$(PDK)/libs.ref
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_io/verilog/$(PDK_CELL_PREFIX)_io.v
VERILOG_SOURCES += $(wildcard $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_udp.v)
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_stdcell.v
VERILOG_SOURCES += $(CURDIR)/gate_level_netlist.v
endif

COMPILE_ARGS += -I$(SRC_DIR)
VERILOG_SOURCES += $(CURDIR)/tb.v
TOPLEVEL = tb
COCOTB_TEST_MODULES = test,test_v2
export PYTHONPATH := $(CURDIR):$(CURDIR)/../sw:$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim
"""

SRAM_LINES = """# Behavioural SRAM model; SIM hides the black box in src/sram_bb.v.
VERILOG_SOURCES += $(CURDIR)/sram_model/RM_IHPSG13_1P_256x16_c2_bm_bist.v \\
                   $(CURDIR)/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v
COMPILE_ARGS += -DFUNCTIONAL -DSIM -DMTR_SRAM
export HAS_SRAM = 1
"""


def replace_once(text, pattern, new):
    text, n = re.subn(pattern, lambda _: new, text, flags=re.M)
    assert n == 1, f"info.yaml: expected one match for {pattern!r}, found {n}"
    return text


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("ff", "sram"):
        sys.exit(__doc__)
    mode = sys.argv[1]
    sram = mode == "sram"
    sources = ["project_v2.v", "mtr_engine_nx.v" if sram else "mtr_engine.v"] + COMMON_SOURCES
    if sram:
        sources.append("sram_bb.v")

    copies = [(V2 / "src/project_v2.v", "src"), (V2 / "test/tb.v", "test"), (V2 / "test/test_v2.py", "test"),
              (V2 / "sw/contract.py", "sw"), (V2 / "project/info.md", "docs")]
    copies += [(p, "programs") for p in (V2 / "programs").glob("*.mtr")]
    if sram:
        copies += [(V2 / "src/mtr_engine_nx.v", "src"), (V2 / "project/sram_bb.v", "src"),
                   (V2 / "project/pdn_cfg.tcl", "src"), (V2 / "project/librelane_plugin_sram_pdn.py", "."),
                   (V2 / "project/odb_stripes.py", ".")]
        shutil.copytree(V2 / "test/sram_model", ROOT / "test/sram_model", dirs_exist_ok=True)
    for source, folder in copies:
        shutil.copy(source, ROOT / folder / source.name)

    info = (ROOT / "info.yaml").read_text()
    info = replace_once(info, r"^  title:.*$", '  title:        "Metronome v2: a protocol emulator with timing contracts"')
    info = replace_once(info, r"^  top_module:.*$", '  top_module:  "tt_um_niharjani_metronome_v2"')
    listing = "  source_files:\n" + "".join(f'    - "{name}"\n' for name in sources)
    info = replace_once(info, r"^  source_files:\n(?:    - .*\n)+", listing)
    (ROOT / "info.yaml").write_text(info)

    config = json.loads((ROOT / "src/config.json").read_text())  # JSON comments keys collapse into one
    extra = json.loads((V2 / "project/config_sram.json").read_text())
    for key in extra:
        config.pop(key, None)  # so switching between ff and sram leaves nothing behind
    if sram:
        config.update(extra)
    (ROOT / "src/config.json").write_text(json.dumps(config, indent=2) + "\n")

    (ROOT / "test/Makefile").write_text(MAKEFILE.format(
        mode=mode, sources=" ".join(sources), sram=SRAM_LINES if sram else ""))

    readme = (ROOT / "README.md").read_text()
    if "# What v2 adds" not in readme:
        (ROOT / "README.md").write_text(readme.rstrip("\n") + "\n\n---\n\n" + (V2 / "README.md").read_text())
    print(f"Switched to v2 ({mode}). Check with: make test")


if __name__ == "__main__":
    main()
