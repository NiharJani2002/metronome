## How it works

Metronome is four small programmable engines behind an SPI host port. An engine runs one
instruction per clock, but an instruction marked `beat` waits for the engine's timebase, a
fractional divider. So code runs at full speed while pins change only on the beat. The assembler
proves that no path through a program can miss a beat, and a sticky `late` flag reports it in
silicon if data starvation ever causes one.

A configurable bit pipeline (CRC up to 32 bits, bit stuffing, NRZI and Manchester line coding,
clock recovery) does the per-bit work that software cannot do at USB or Ethernet rates.

## How to test

1. Clock the chip at 60 MHz and pulse `rst_n`.
2. Read address `0x0315` over SPI (`ui[5]` CS_n, `ui[6]` SCK, `ui[7]` MOSI, `uo[7]` MISO, SCK at
   6 MHz or less). It returns `0x4D`.
3. Assemble a program: `python3 sw/mtrasm.py programs/uart_tx.mtr --hex`.
4. Load it with `sw/host.py`, start the engine, push bytes to its FIFO and watch `uo[0]`.

## External hardware

UART, SPI, I2C, WS2812 and PS/2 need only wires or pull-ups. USB low speed needs series and
pull resistors or a USB PHY Pmod. 10BASE-T needs a line driver and magnetics, plus a 60 MHz
crystal-grade clock. CAN needs a transceiver.
