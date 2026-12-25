# Formal proofs (needs yosys, z3 and SymbiYosys). Author: Nihar Mahesh Jani.
SBY ?= sby
all: timebase fifo engine contract
timebase fifo engine contract:
	$(SBY) -f $@.sby
.PHONY: all timebase fifo engine contract
