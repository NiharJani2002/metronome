# The v2 proofs (yosys, z3, SymbiYosys). Author: Nihar Mahesh Jani.
SBY ?= sby
all: equiv pc_next unbounded
equiv:
	cd ../.. && yosys -q -s v2/formal/equiv.ys
pc_next:
	$(SBY) -f pc_next.sby
unbounded:
	$(SBY) -f contract_unbounded.sby
.PHONY: all equiv pc_next unbounded
