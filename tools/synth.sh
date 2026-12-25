#!/bin/sh
# SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
# SPDX-License-Identifier: Apache-2.0
# Area and logic-depth check on the real CMOS5L cells. Author: Nihar Mahesh Jani.
# Usage: LIB=path/to/sg13cmos5l_stdcell_typ_1p20V_25C.lib tools/synth.sh
set -e
mkdir -p build
yosys -q -l build/synth.log -p "
  read_verilog -sv -Isrc src/project.v src/mtr_engine.v src/mtr_timebase.v src/mtr_fifo.v src/mtr_spi.v;
  synth -top tt_um_niharjani_metronome -flatten;
  dfflibmap -liberty $LIB; abc -liberty $LIB; opt_clean;
  tee -o build/area.txt stat -liberty $LIB;
  write_verilog -noattr build/gate_level_netlist.v"
grep -E "Number of cells|Chip area" build/area.txt
