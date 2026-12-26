#!/bin/sh
# Gate-level run of the v2 tests (pre-layout, zero delay). Author: Nihar Mahesh Jani.
# Usage (from the repo root, after v2/tools/synth.sh sram|ff):
#   CELLS=path/to/sg13cmos5l_stdcell/verilog v2/tools/gl_sim.sh sram|ff [COCOTB_TEST_FILTER=...]
set -e
MODE=${1:-ff}; [ $# -gt 0 ] && shift
# Same Icarus work-around as tools/gl_sim.sh: wire the undriven delayed_* nets straight through.
sed -e '/^[[:space:]]*wire delayed_/d' -e 's/delayed_\([A-Z_]*[A-Z]\)/\1/g' \
  "$CELLS/sg13cmos5l_stdcell.v" > build/cells_zero_delay.v
cd v2/test
rm -rf sim_build/gl_$MODE
SRCS="$CELLS/sg13cmos5l_udp.v $PWD/../../build/cells_zero_delay.v $PWD/../../build/v2_netlist_$MODE.v $PWD/tb.v"
EXTRA=""
if [ "$MODE" = sram ]; then
  SRCS="$SRCS $PWD/sram_model/RM_IHPSG13_1P_256x16_c2_bm_bist.v $PWD/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v"
  EXTRA="HAS_SRAM=1"
fi
env $EXTRA make SIM_BUILD=sim_build/gl_$MODE VERILOG_SOURCES="$SRCS" COMPILE_ARGS="-g2012 -DFUNCTIONAL" "$@"
