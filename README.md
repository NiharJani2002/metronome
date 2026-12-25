![gds](../../workflows/gds/badge.svg) ![test](../../workflows/test/badge.svg) ![verify](../../workflows/verify/badge.svg)

# Metronome: run at full speed, touch pins on the beat

My entry for the Jane Street protocol emulator ASIC competition. IHP CMOS5L, Tiny Tapeout 8x4.
**Nihar Mahesh Jani**

## The problem I wanted to fix

A bit-banging processor usually gets its timing by counting instructions. Add one branch for a
CRC or an empty FIFO and every later edge moves, so you pad the other path with delays and recount.

I split the two clocks apart. **Code runs one instruction per cycle. An instruction marked `beat`
waits for the engine's timebase.** Whatever happens in between cannot move an edge.

```asm
.beat 115200            ; one beat = one UART bit
next:
    pull                ; sleeps until the host sends a byte
    set tx 0 beat       ; start bit
    out tx, 8 beat      ; eight data bits
    set tx 1 beat       ; stop bit
    jmp next
```

The timebase is a 16.8 fixed-point divider, so 115200 baud from 60 MHz (520.83 cycles) averages
out to within a few ppm, with at most one cycle of jitter per beat.

## The part I am proudest of: timing contracts

"Whatever happens in between cannot move an edge" is true only if the code gets back in time.
So the assembler walks every path through a program and checks that no stretch of free
instructions is longer than `floor(beat) - 1` cycles.

```
$ python3 sw/mtrasm.py programs/eth_10base_t_tx.mtr
programs/eth_10base_t_tx.mtr: 17/64 words, worst 2 free cycles, budget 2 -> timing PROVEN
```

That is 10 Mbit Ethernet with a 3-cycle beat, where one more instruction would break the wire,
and I know it before loading the chip. I back the promise three ways:

- **Formal:** for every stream of jumps, loads, pin writes, waits, measurements and on-beat
  shifts that obeys the checker's rule, the real RTL never raises `late` (bounded proof, 32
  cycles, beats of 1 to 8 cycles). Allow one extra free cycle and it fails at once.
- **Fuzzing:** 4,000 random programs; 2,797 passed the checker and none of them missed a beat.
- **Silicon:** a sticky `late` flag catches the one thing software cannot prove, a FIFO that the
  host failed to fill in time.

This fuzzer found a real bug in my RTL: `meas ... beat` could arm the deadline monitor if the
pulse happened to end on a beat. My first formal harness missed it because it was stricter than
the checker. I fixed the RTL, then fixed the harness until it caught the old bug.

## Architecture

```mermaid
flowchart LR
  H[RP2350 host] -- SPI --> P[program, config, FIFOs]
  P --> E0[engine 0<br/>64 words, 64-byte TX]
  P --> E1[engines 1-3<br/>32 words, 16-byte TX]
  T[fractional timebase<br/>+ edge resync] --> E0
  E0 --> B[shifter - CRC - stuffer - line coder]
  B --> IO[8 bidir, 7 out, 8 in]
  E1 --> IO
  IO --> E0
```

(Each engine has its own timebase and bit pipeline; the diagram shows one.)

- **Private program memory per engine**, so one protocol can never steal cycles from another.
- **One CRC circuit for every polynomial.** CRCs are defined on wire bit order, so a single
  right-shifting LFSR does CRC-5, 8, 15, 16 and 32, and parity as a 1-bit CRC.
- **Invisible bit stuffing.** A stuffed bit stretches the current `out` or `in`; firmware never
  counts it. It handles USB (six ones) and CAN (five equal bits).
- **Line coding** NRZ, NRZI and Manchester, with differential and open-drain pin modes.
- **Clock recovery:** every edge on a chosen pin re-centres the sampling beat.
- **Side-set** moves a clock pin in the same cycle as the data.

Full encoding and register map: [docs/ISA.md](docs/ISA.md).

## What it speaks

Every row is a program in `programs/`. "Tested" means an independent decoder or device model in
`test/` checked the pins, both on RTL and on my synthesized gate netlist.

| Protocol | Program | What the test checks |
|---|---|---|
| UART TX / RX | `uart_tx`, `uart_rx` | bytes, edge grid within 1 cycle, RX with 2% clock error |
| SPI controller, modes 0 and 3 | `spi_controller_mode0/3` | full duplex against a target model |
| SPI target | `spi_target` | one byte per select |
| I2C controller (write) | `i2c_controller` | ACKs, clock stretching, SCL high time |
| USB low speed DATA packet TX | `usb_ls_tx` | NRZI, stuffing, CRC16, 2-bit EOP |
| USB low speed DATA packet RX | `usb_ls_rx` | ±1.5% clock error, bad CRC rejected |
| 10BASE-T frame TX | `eth_10base_t_tx` | Manchester, SFD, FCS against `zlib.crc32`, TP_IDL |
| CAN base frame TX | `can_tx` | stuffing and CRC15 |
| WS2812, PS/2, 1-Wire reset | `ws2812`, `ps2_rx`, `onewire_reset` | pulse widths and bytes |

`eth_link_pulse` (16 ms spacing) is too slow for RTL simulation and is checked on the model only.

## Things it can do that I did not design a circuit for

- **Learn a baud rate** (`uart_autobaud`): time one start bit, make it the beat, talk back.
- **Probe unknown signals** (`sniffer`): report high-pulse widths in clock cycles.
- **Inject faults** (`glitch_uart`): plant a 16.7 ns glitch at an exact point in a frame.
- **Test itself:** one engine can read another's outputs, and a test measures UART TX that way.

## Verification at a glance

| Layer | Result |
|---|---|
| Chip tests through the pins | 19/19 on RTL, 19/19 on the pre-layout gate netlist |
| Lockstep fuzz, RTL vs Python model | 600,000 cycles, every output and register compared |
| Formal | timebase, FIFO, per-instruction properties (k-induction); timing theorem (bounded) |
| Mutation testing | 21 deliberate RTL bugs, 21 caught |

Details and how to rerun: [docs/VERIFICATION.md](docs/VERIFICATION.md).

## Size and speed (before place and route)

21,918 standard cells, 5,373 flip-flops, 0.48 mm² of cell area, about half of the 8x4 tile area.
The longest logic path is about 3.6 ns typical and 5.7 ns slow corner without wiring, against a
16.7 ns clock. The GDS workflow gives the real numbers. All memory is flip-flops, no SRAM macros.

## What it does not do

- No silicon yet, so nothing here has been measured on a real wire.
- USB is the packet layer only: no enumeration or automatic handshake.
- Ethernet and CAN are transmit only; CAN has no arbitration or ACK check.
- I2C is controller write only; the SPI target handles one byte per select.
- USB, Ethernet and CAN need external analog parts (see [docs/info.md](docs/info.md)).
- The timing contract assumes the beat does not get faster at run time (`setp`), and it cannot
  see data starvation. The `late` flag covers both.

## Try it

```sh
pip install -r test/requirements.txt      # plus Icarus Verilog
make test fuzz contract                   # chip tests, lockstep fuzz, timing-contract fuzz
python3 sw/mtrasm.py programs/*.mtr       # assemble and prove every program
```

On the demo board, give `sw/host.py` a function that performs one SPI transaction:

```python
chip = Metronome(spi_xfer)                # spi_xfer(bytes) -> bytes, CS handled inside
chip.load(0, image); chip.start(0); chip.send(0, b"hello")
```

## Repository map

`src/` RTL · `sw/` assembler, model, host driver · `programs/` protocols · `test/` cocotb ·
`formal/` proofs · `tools/` synthesis, gate sim, mutation · `docs/` notes

## Background 

The ideas come from precision-timed processors and hardware verification papers; what I took from
each is in [docs/RESEARCH.md](docs/RESEARCH.md). 

## License and citation

Apache 2.0, see [LICENSE](LICENSE). If you redistribute this or build on its code, keep the
copyright lines and the [NOTICE](NOTICE) attribution. If you use its ideas in a paper or project,
please cite it using [CITATION.cff](CITATION.cff).
