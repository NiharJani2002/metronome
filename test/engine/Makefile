# Lockstep RTL-vs-model fuzzing of a single engine. Author: Nihar Mahesh Jani.
SIM ?= icarus
TOPLEVEL_LANG = verilog
SRC = $(CURDIR)/../../src
VERILOG_SOURCES = $(SRC)/mtr_engine.v $(SRC)/mtr_timebase.v $(CURDIR)/tb_engine.v
COMPILE_ARGS += -g2012
COCOTB_TOPLEVEL = tb_engine
COCOTB_TEST_MODULES = test_diff
export PYTHONPATH := $(CURDIR)/../../sw:$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim
