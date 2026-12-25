#!/bin/sh
# SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
# SPDX-License-Identifier: Apache-2.0
# Run the chip tests on my synthesized netlist with IHP's cell models. Author: Nihar Mahesh Jani.
# This is a pre-layout check; the Tiny Tapeout gl_test job repeats it after place and route.
# Usage: CELLS=path/to/sg13cmos5l_stdcell/verilog tools/gl_sim.sh   (run tools/synth.sh first)
set -e
mkdir -p build
cp build/gate_level_netlist.v test/gate_level_netlist.v
# Icarus 12 ignores timing checks, which leaves the models' delayed_* nets undriven (no flop
# would ever clock). For this zero-delay run I wire each one straight to its real signal.
sed -e '/^[[:space:]]*wire delayed_/d' -e 's/delayed_\([A-Z_]*[A-Z]\)/\1/g' \
  "$CELLS/sg13cmos5l_stdcell.v" > build/cells_zero_delay.v
cd test
rm -rf sim_build/gl
make SIM_BUILD=sim_build/gl GATES=yes \
  VERILOG_SOURCES="$CELLS/sg13cmos5l_udp.v $PWD/../build/cells_zero_delay.v $PWD/gate_level_netlist.v $PWD/tb.v" \
  "$@"
