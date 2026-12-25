# How I verified Metronome

I wanted each layer to catch what the others cannot.

## 1. Chip tests through the pins (`test/test.py`)

19 cocotb tests load real programs over SPI and judge only the pins. The decoders in
`test/protocols.py` use textbook MSB-first CRCs and `zlib.crc32`, so the right-shifting hardware
LFSR is checked against a different derivation. They run on RTL and on the gate netlist.

    make test
    LIB=.../sg13cmos5l_stdcell_typ_1p20V_25C.lib tools/synth.sh
    CELLS=.../sg13cmos5l_stdcell/verilog tools/gl_sim.sh      # slow: about 7 minutes

The gate run is pre-layout and zero-delay. Icarus 12 does not drive the cell models' `delayed_*`
nets, so the script wires them through in a temporary copy. The Tiny Tapeout `gl_test` job is the
authoritative post-layout run.

## 2. Lockstep fuzzing (`test/engine`)

A Python model of the engine runs beside the RTL; every output and register is compared every
cycle. Random programs that reach new control states are kept and mutated (the DifuzzRTL idea).
1,500 programs, 600,000 cycles, about 1,500 distinct control-state tuples.

    make fuzz

The model and RTL come from the same ISA description, so this finds implementation slips, not a
wrong idea of a protocol. Layer 1 is for that.

## 3. Timing-contract fuzzing (`test/test_contract.py`)

4,000 random programs: whatever the checker calls proven must never set `late`. Result: 2,797
proven with no miss, 1,203 rejected, 717 of those seen to miss within 600 cycles (the rest are
paths not reached, or the checker being cautious).

    make contract

## 4. Formal (`formal/`)

| Job | Method | Claim |
|---|---|---|
| `timebase` | k-induction | beats are never closer than floor(P) or further than ceil(P) cycles |
| `fifo` | k-induction, 4-deep instance | no overflow; an arbitrary byte comes out intact |
| `engine` | k-induction | per-instruction effects; no pin or FIFO activity while stalled; stuff run bounded |
| `contract` | bounded, 32 cycles | a budget-respecting instruction stream never misses a beat |

The timebase proof assumes a stable period. The engine proof assumes configuration changes only
during restart. The contract proof is bounded, covers periods of 1 to 8 cycles, assumes shifts in
it are on the beat, and leaves out `pull`, `push`, `sync` and `setp`; layer 3 covers those except
`setp`.

    make formal        # yosys 0.33, z3, SymbiYosys

## 5. Mutation testing (`tools/mutate.py`)

21 deliberate bugs, each must make a test fail. The first run let two survive: nothing overfilled
a FIFO (I added a test), and popping one SPI clock late turned out to behave identically, so I
replaced it with a mutant that matters (a host write popping the RX FIFO). Now 21 of 21.

    make mutate

## Bugs these layers found

- `meas ... beat` could arm the deadline monitor by coincidence (contract fuzz).
- Reading an empty FIFO put unknown values on MISO (chip tests).
- The host had no way to clear a flag raised by an engine (chip tests).

## Not verified

Place-and-route timing, the Tiny Tapeout precheck, anything on real silicon or a real peer device.
