# What v2 adds

**Nihar Mahesh Jani.** Everything here is new files under `v2/`, built on my v1 engine without
editing it. The same AI disclosure as v1 applies (`docs/AI_USAGE.md`).

## A timing rule proven for all time, and two holes it exposed

`v2/formal/contract_unbounded_top.v` proves by k-induction that the engine never misses a beat
when a program keeps to the budget: any beat from 1 to 65,535 cycles, with or without clock
recovery, any configuration and any pin activity. It assumes the transmit FIFO does not run dry
and that `setp` never picks a faster beat than the one checked.

Writing that proof showed my v1 checker was too generous. It charged nothing for `sync` or `setp`,
which can sit on a beat and swallow it, and it under-counted stuffed shifts that are not on the
beat (`.stuff same 2` or `3`). `v2/sw/contract.py` closes both, and the proof's `old_rule` task
shows the `sync` hole on the real RTL. No program shipped here does either thing.

## Ethernet receive, as a program

`eth_10base_t_rx` decodes Manchester at 6 samples per bit, finds the start-of-frame delimiter,
and lets the CRC unit check the FCS. Tested with edges displaced by one sample, and separately with
±0.5% clock error. It needs an external receiver that gives RD+ and RD-. The FIFO holds 64 bytes
and SPI is slower than the wire, so only short frames are practical.

## A USB handshake done by two engines

Engine 0 receives a DATA packet and raises a flag; engine 1 waits for the bus to return to idle,
sends ACK and releases the lines. In simulation the ACK starts 3.1 bit times after the host's
end-of-packet (USB allows 2 to 6.5). A bad CRC gets silence. Addresses and tokens are not checked.

## Program memory in SRAM

| | v2 flip-flop | v2 SRAM |
|---|---|---|
| Program words | 160 | 1,024, in banks (4 for engine 0, 8 for the others) |
| Standard cell area | 0.515 mm² | 0.310 mm² |
| Macro area | none | 4 × 0.028 mm² |
| Flip-flops | 5,761 | 3,213 |
| Longest path, slow corner | 5.6 ns | about 10.7 ns (4.7 logic, 6.0 memory) |

Figures are from synthesis, before place and route and without wiring, against a 16.7 ns clock. A memory answers one cycle after it is asked,
so `v2/tools/derive_engine.py` makes an engine with one extra output, the next program address. It
is proven equal to the original (736 of 736 points). Select a bank at `0x0318 + engine` while that
engine is stopped, then restart it.

**Treat the SRAM build as experimental.** Its power hookup follows Tiny Tapeout's
`ttihp-cmos5l-sram-example`, which has an open report of failing the IR-drop step on the current
tool version, and I have not run place and route. Use it only if `gds` and `precheck` pass, and do
not work around a failure by editing only the macro's LEF.

## Building and checking

```sh
make -C v2/test              # 19 v1 tests plus the v2 ones, flip-flop memory
make -C v2/test SRAM=1       # the same with the SRAM model
make -C v2/formal            # equivalence, pc_next and the unbounded timing proof
python3 v2/sw/contract.py programs/*.mtr v2/programs/*.mtr
python3 v2/tools/mutate_v2.py
```

To build v2 as the chip, do it on a branch, because this edits `info.yaml` and the test files:

```sh
git checkout -b v2
python3 v2/tools/switch.py ff        # or: sram
git add -A && git commit -m "Build v2" && git push -u origin v2
```

On that branch the manual mutation job still aims at v1's top level; use `v2/tools/mutate_v2.py`.
