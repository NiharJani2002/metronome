# What I built on

| Work | Idea I took | Where it landed |
|---|---|---|
| Edwards and Lee, *The Case for the Precision Timed (PRET) Machine*, DAC 2007 | timing belongs in the instruction set; a deadline instruction | the `beat` modifier and the separate timebase |
| Zimmer, Broman, Shaver, Lee, *FlexPRET*, RTAS 2014 | isolate hardware threads; detect a missed deadline in hardware | private program memory per engine, sticky `late` flag |
| Reid et al., *End-to-End Verification of ARM Processors with ISA-Formal*, CAV 2016 | check each instruction's effect as its own property | `formal/engine_props.vh` |
| Hur et al., *DifuzzRTL*, IEEE S&P 2021 | differential fuzzing steered by control-state coverage | `test/engine/test_diff.py` |
| *OpenSerDes: An Open Source Process-Portable All-Digital Serial Link*, arXiv:2105.13256 | clock recovery by oversampling with plain standard cells | edge resync of the beat |

## Prior art, and what is different here

The RP2040/RP2350 PIO is the obvious relative: small state machines, side-set, shift registers.
PIO times pins by instruction count, delay fields and a divider that slows the whole state
machine. I divide only pin time, so the engine keeps all 60 MHz for decisions between beats.

XMOS devices have timed ports and a static timing analyser, so checking deadlines in software is
not new. What I have not seen is that idea on a PIO-sized engine with the checker's rule also
proven against the RTL. I do not claim nobody has done it.

The bit pipeline (CRC, stuffing, line code) is made of well known blocks. My choice was to make
them configurable transforms on a bit stream instead of fixed UART, SPI or USB peripherals.

## Next steps I would take

SRAM-backed program memory, a second FIFO direction for Ethernet receive experiments, USB
handshake turnaround by passing flags between engines, and an unbounded proof of the timing rule.
