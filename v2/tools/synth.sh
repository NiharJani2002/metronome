#!/bin/sh
# Area and logic depth of v2 on the real CMOS5L cells. Author: Nihar Mahesh Jani.
# Usage (from the repo root): LIB=path/to/sg13cmos5l_stdcell_typ_1p20V_25C.lib v2/tools/synth.sh ff|sram
set -e
MODE=${1:-ff}
mkdir -p build
EXTRA=""; DEF=""
if [ "$MODE" = sram ]; then EXTRA=v2/project/sram_bb.v; DEF=-DMTR_SRAM; fi
SRC="src/mtr_timebase.v src/mtr_fifo.v src/mtr_spi.v src/mtr_engine.v v2/src/mtr_engine_nx.v v2/src/project_v2.v"
yosys -q -l build/v2_synth_$MODE.log -p "
  read_verilog -sv $DEF $SRC $EXTRA;
  synth -top tt_um_niharjani_metronome_v2 -flatten;
  dfflibmap -liberty $LIB; abc -liberty $LIB; opt_clean;
  tee -o build/v2_area_$MODE.txt stat -liberty $LIB;
  write_verilog -noattr build/v2_netlist_$MODE.v"
grep -E "Number of cells|Chip area|dfrbpq|RM_IHPSG13" build/v2_area_$MODE.txt
