# Shortcuts for every check in docs/VERIFICATION.md. Author: Nihar Mahesh Jani.
SBY ?= sby
test:
	$(MAKE) -C test
	python3 -m cocotb_tools.check_results test/results.xml
fuzz:
	$(MAKE) -C test/engine RUNS=1500
	python3 -m cocotb_tools.check_results test/engine/results.xml
contract:
	python3 -m pytest -q test/test_contract.py
formal:
	$(MAKE) -C formal SBY="$(SBY)"
mutate:
	python3 tools/mutate.py
asm:
	python3 sw/mtrasm.py programs/*.mtr
.PHONY: test fuzz contract formal mutate asm
