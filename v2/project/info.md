## How it works

Metronome v2 is four small programmable engines behind an SPI host port. An engine runs one
instruction per clock, but an instruction marked `beat` waits for the engine's timebase, so code
runs at full speed while pins change only on the beat.

v2 adds a 64-byte receive FIFO on engine 0 (a whole minimum Ethernet frame), a USB low-speed
handshake done by two engines passing flags, and an optional build with program memory in four
IHP 256 x 16 SRAM macros, split into host-selected banks.

## How to test

1. Clock the chip at 60 MHz and pulse `rst_n`.
2. Read `0x0315` over SPI (`ui[5]` CS_n, `ui[6]` SCK, `ui[7]` MOSI, `uo[7]` MISO, SCK at 6 MHz or
   less). It returns `0x4D`. Address `0x031C` returns `0x20`, or `0x21` for the SRAM build.
3. Load a program from `programs/` with `sw/host.py`, start the engine and use its FIFOs.

## External hardware

UART, SPI, I2C, WS2812 and PS/2 need only wires or pull-ups. USB low speed needs a USB PHY Pmod or
resistors. 10BASE-T needs a line driver or receiver and magnetics. CAN needs a transceiver.
