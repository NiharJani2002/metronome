# v2 tests: my original 19 run unchanged against the new chip, then the new ones.
# Author: Nihar Mahesh Jani.   make            (flip-flop program memory)
#                              make SRAM=1     (IHP SRAM macros, behavioural model)
SIM ?= icarus
TOPLEVEL_LANG = verilog
ROOT = $(CURDIR)/../..
VERILOG_SOURCES = $(ROOT)/src/mtr_timebase.v $(ROOT)/src/mtr_fifo.v $(ROOT)/src/mtr_spi.v \
                  $(ROOT)/src/mtr_engine.v $(CURDIR)/../src/mtr_engine_nx.v \
                  $(CURDIR)/../src/project_v2.v $(CURDIR)/tb.v
COMPILE_ARGS += -g2012
ifeq ($(SRAM),1)
VERILOG_SOURCES += $(CURDIR)/sram_model/RM_IHPSG13_1P_256x16_c2_bm_bist.v \
                   $(CURDIR)/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v
COMPILE_ARGS += -DMTR_SRAM -DFUNCTIONAL
SIM_BUILD = sim_build/sram
export HAS_SRAM = 1
endif
COCOTB_TOPLEVEL = tb
COCOTB_TEST_MODULES = test,test_v2
export PYTHONPATH := $(CURDIR):$(ROOT)/test:$(ROOT)/sw:$(CURDIR)/../sw:$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim
