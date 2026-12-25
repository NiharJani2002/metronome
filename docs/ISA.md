# Instruction set and register map

## Encoding

Every instruction is 16 bits: `[15:12] opcode, [11] beat, [10] side enable, [9] side value,
[8:0] operand`. Each takes one clock unless it has to wait.

| Op | Assembly | Operand | Meaning |
|---|---|---|---|
| 0 | `jmp [cond] label` | cond[8:6], target[5:0] | always, `x--`, `y--`, `pin`, `!pin`, `z`, `!z`, `tx` |
| 1 | `jmp cond label` | cond[8:6], target[5:0] | `crcok`, `!crcok`, `se0`, `late`, `x==0`, `stufferr`, `flag0`, `flag1` |
| 2 | `wait ...` | kind[8:6], value[5:0] | `low/high/rise/fall/edge pin`, `ticks n`, `flag n` |
| 3 | `out pin[, 8\|7] [+crc] [diff]`, `outcrc pin` | count[8:7], diff, crc, pin | shift bits out through the pipeline |
| 4 | `in pin[, 8\|7] [+crc] [eop]` | count[8:7], eop, crc, pin | shift bits in; `eop` stops on SE0 and sets z |
| 5 | `set pin v [diff\|both\|od]` | mode[7:6], v, pin | drive one pin or a pair |
| 6,7,8 | `ldx n`, `ldy n`, `ldo n` | imm8 | load X, Y or the output shifter |
| 9 | `cmp n`, `cmpm n` | mask[8], imm8 | z = (isr == n), or ((isr & y) == n) |
| A | see below | sub[8:5], param[4:0] | housekeeping |
| B | `meas low\|high pin` | level[5], pin | t = width of the next pulse, in cycles |

Opcodes C to F are reserved and do nothing.

Sub-operations of opcode A, in number order from 0: `nop`, `pull`, `push`, `mov x isr`,
`mov osr x`, `mov isr tl|th`, `crcinit`, `sync [half]`, `setp`, `stuff on|off`, `irq n`,
`mov x y`, `linereset 0|1`, `mov y isr`.

## Modifiers

- `beat`: do this on the next beat (each bit of a multi-bit shift takes its own beat).
- `side 0|1`: when the instruction completes, also write the side pin.

## Pins

0-7 are `uio0-7`, 8-14 are `uo0-6`, 16-23 are `ui0-7`. Reading a `uo` pin returns what the chip
is driving, so one engine can watch another. Inputs pass through two flip-flops.

## Directives

`.beat <Hz>`, `.beat_cycles <n>`, `.clock <Hz>`, `.pin name target`, `.shift msb|lsb`,
`.autopull`, `.autopush`, `.od`, `.line nrz|nrzi|manchester`, `.stuff ones|same <n>`,
`.crc parity|usb5|maxim8|can15|usb16|eth32`, `.jmppin`, `.sidepin pin [od]`, `.resync pin`.

## The timing rule

Between two `beat` instructions a path may run at most `floor(beat) - 1` free cycles
(`floor(beat / 2) - 1` with `.resync`, because an edge can pull the next beat closer). `wait` on a
pin or flag, `meas`, `sync` and `setp` hand timing to something else, so counting stops until the
next beat.

## SPI host protocol

Mode 0, SCK at most clk/10. Two header bytes `{write, addr[14:8]}`, `addr[7:0]`, then data.
The address auto-increments except on FIFO ports.

| Address | Content |
|---|---|
| `0x0000 + 0x80*e` | program memory of engine e, little-endian words |
| `0x0200 + 0x20*e` | configuration of engine e (below) |
| `0x0300 + e` | write: push TX FIFO, read: pop RX FIFO (empty reads 0) |
| `0x0310` | run enable, one bit per engine |
| `0x0311` | restart: rewind engines and flush their FIFOs |
| `0x0312` | read `{stuff_err[3:0], late[3:0]}`; write ones to clear that engine's sticky flags |
| `0x0313` | `{rx_not_empty[3:0], tx_not_full[3:0]}` |
| `0x0314` | RX overflow per engine |
| `0x0315` | ID, `0x4D` |
| `0x0316` / `0x0317` | shared flags: write to raise / to clear (read at `0x0316`) |

Configuration bytes: 0 = `{stuff_same, stuff_en, line[1:0], od, autopush, autopull, msb_first}`,
1 = `{resync_en, side_od, crc_inv, 0, 0, stuff_len[2:0]}`, 2 = jmp pin, 3 = side pin,
4 = resync pin, 5 = CRC length, 6-8 = beat period (cycles × 256), 12-15 = polynomial
(bit-reversed), 16-19 = CRC start value, 20-23 = good residue. Configure only while stopped.
