// SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
// SPDX-License-Identifier: Apache-2.0
// One Metronome engine: a tiny CPU that runs at full clock and touches pins on the beat.
// Author: Nihar Mahesh Jani. The instruction set is documented in docs/ISA.md.
`default_nettype none

module mtr_engine #(parameter AW = 6) (
    input  wire          clk,
    input  wire          rst_n,
    input  wire          run,          // host enable
    input  wire          restart,      // rewind the program and clear run-time state
    output reg  [AW-1:0] pc,
    input  wire [15:0]   instr,
    input  wire [23:0]   pins,         // 0-7 uio, 8-15 uo readback, 16-23 ui
    input  wire [23:0]   pins_d,       // the same pins one cycle ago, for edge detection
    output wire [15:0]   wm, wv,       // pin write mask and value (uio low byte, uo high byte)
    output wire [7:0]    om, ov,       // uio output-enable mask and value
    input  wire [7:0]    tx_head,
    input  wire          tx_empty,
    output wire          tx_pop,
    output wire [7:0]    rx_data,
    output wire          rx_push,
    input  wire          rx_full,
    input  wire [3:0]    flags,        // four flags shared between engines and host
    output reg  [3:0]    flag_set, flag_clr,
    input  wire          cfg_we,
    input  wire [4:0]    cfg_addr,
    input  wire [7:0]    cfg_data,
    input  wire          clr_status,
    output reg           late,         // sticky: I missed a beat
    output reg           stuff_err,    // sticky: received stream broke the stuffing rule
    output reg           rx_ovf        // sticky: a received byte was dropped
);
    localparam OP_JMPA = 4'h0, OP_JMPB = 4'h1, OP_WAIT = 4'h2, OP_OUT  = 4'h3,
               OP_IN   = 4'h4, OP_SET  = 4'h5, OP_LDX  = 4'h6, OP_LDY  = 4'h7,
               OP_LDO  = 4'h8, OP_CMP  = 4'h9, OP_SYS  = 4'hA, OP_MEAS = 4'hB;
    localparam S_PULL = 4'd1, S_PUSH = 4'd2, S_MOVXI = 4'd3, S_MOVOX = 4'd4, S_MOVIT = 4'd5,
               S_CRCINIT = 4'd6, S_SYNC = 4'd7, S_SETP = 4'd8, S_STUFF = 4'd9, S_IRQ = 4'd10,
               S_MOVXY = 4'd11, S_LINE = 4'd12, S_MOVYI = 4'd13;
    localparam L_NRZI = 2'd1, L_MANCH = 2'd2;

    // ---- configuration, written by the host before the engine is enabled ----
    reg        msb_first, autopull, autopush, od, stuff_en, stuff_same;
    reg [1:0]  line;
    reg [2:0]  stuff_len;
    reg        crc_inv, side_od, resync_en;
    reg [4:0]  jmp_pin, side_pin, resync_pin;
    reg [5:0]  crc_len;
    reg [23:0] period;
    reg [31:0] poly, crc_init, residue;

    // ---- run-time state ----
    reg [7:0]  x, y, osr, isr;
    reg [3:0]  osr_n;
    reg [2:0]  isr_n, run_len;
    reg [31:0] crc;
    reg [15:0] t;
    reg [5:0]  cnt;
    reg        z, last_bit, cur_bit, tx_level, rx_prev, mphase, armed, measuring;

    wire [3:0]  op      = instr[15:12];
    wire        onbeat  = instr[11];
    wire        side_en = instr[10];
    wire        side_v  = instr[9];
    wire [8:0]  arg     = instr[8:0];
    wire [3:0]  sub     = arg[8:5];
    wire [2:0]  kind    = arg[8:6];
    wire [31:0] p32     = {8'd0, pins};
    wire [31:0] pd32    = {8'd0, pins_d};
    wire        pin_now = p32[arg[4:0]];
    wire        pin_was = pd32[arg[4:0]];
    wire [4:0]  pin_hi  = arg[4:0] + 5'd1;
    wire [4:0]  jmp_hi  = jmp_pin + 5'd1;

    wire is_wait    = (op == OP_WAIT);
    wire is_out     = (op == OP_OUT);
    wire is_in      = (op == OP_IN);
    wire is_sys     = (op == OP_SYS);
    wire wait_ticks = is_wait && (kind == 3'd5);

    // ---- timebase: SYNC and SETP re-anchor it, and so does an edge when resync is on ----
    wire tick, step, retire;
    wire do_sync = step && is_sys && (sub == S_SYNC);
    wire do_setp = step && is_sys && (sub == S_SETP);
    wire edge_resync = run && resync_en && (p32[resync_pin] ^ pd32[resync_pin]);

    mtr_timebase u_tb (
        .clk(clk), .rst_n(rst_n), .run(run), .period(period),
        .load_full(restart | do_setp | (do_sync & ~arg[0])),
        .load_half(edge_resync | (do_sync & arg[0])),
        .tick(tick)
    );
    wire beat_ok = ~onbeat | tick;

    // ---- WAIT conditions ----
    reg wait_cond;
    always @* begin
        case (kind)
            3'd0:    wait_cond = ~pin_now;
            3'd1:    wait_cond = pin_now;
            3'd2:    wait_cond = pin_now & ~pin_was;
            3'd3:    wait_cond = ~pin_now & pin_was;
            3'd4:    wait_cond = pin_now ^ pin_was;
            3'd6:    wait_cond = flags[arg[1:0]];
            default: wait_cond = 1'b1;
        endcase
    end
    wire ticks_done = tick && ({1'b0, cnt} + 7'd1 >= {1'b0, arg[5:0]});

    // ---- bit pipeline: shifter -> CRC tap -> bit stuffer -> line coder -> pin ----
    wire [5:0] nbits = (arg[8:7] == 2'd1) ? 6'd8 :
                       (arg[8:7] == 2'd2) ? crc_len :
                       (arg[8:7] == 2'd3) ? 6'd7 : 6'd1;
    wire manch      = (line == L_MANCH);
    wire half2      = is_out & mphase;  // second half of a Manchester bit
    wire stuff_pend = stuff_en && (stuff_len != 3'd0) && (run_len == stuff_len);
    wire src_crc    = is_out && (arg[8:7] == 2'd2);
    wire refill     = autopull && (osr_n == 4'd0);
    wire need_data  = is_out && !half2 && !stuff_pend && !src_crc;
    wire starve     = need_data && refill && tx_empty;
    wire [7:0] src_byte = refill ? tx_head : osr;
    wire data_bit   = src_crc ? (crc[0] ^ crc_inv) : (msb_first ? src_byte[7] : src_byte[0]);
    wire wire_bit   = stuff_pend ? ~last_bit : data_bit;
    wire level      = half2            ? cur_bit :
                      (line == L_NRZI) ? (wire_bit ? tx_level : ~tx_level) :
                      manch            ? ~wire_bit : wire_bit;

    // Receive side mirrors it: pin -> line decoder -> destuffer -> CRC -> shifter.
    wire in_bit = (line == L_NRZI) ? ~(pin_now ^ rx_prev) : pin_now;
    // With the EOP flag, two low lines (USB SE0) end the IN early and set Z.
    wire eop    = is_in && arg[6] && !pin_now && !p32[pin_hi];
    wire [7:0] isr_next = msb_first ? {isr[6:0], in_bit} : {in_bit, isr[7:1]};

    wire xfer_bit = is_in ? in_bit : wire_bit;
    wire [2:0] run_next = stuff_pend ? {2'd0, stuff_same} :
                          stuff_same ? ((xfer_bit == last_bit) ? run_len + 3'd1 : 3'd1) :
                          (xfer_bit ? run_len + 3'd1 : 3'd0);
    wire [5:0] cnt_next = stuff_pend ? cnt : cnt + 6'd1;
    // An instruction only finishes once any owed stuff bit has also gone past.
    wire pend_next = stuff_en && (stuff_len != 3'd0) && (run_next == stuff_len);
    wire last_step = (cnt_next >= nbits) && !pend_next;
    wire out_done  = manch ? (mphase && (cnt >= nbits) && !stuff_pend) : last_step;

    // ---- when can this instruction make progress? ----
    reg ready;
    always @* begin
        case (op)
            OP_WAIT: ready = wait_ticks ? ticks_done : (wait_cond && beat_ok);
            OP_OUT:  ready = beat_ok && !starve;
            OP_SYS:  ready = beat_ok && !(sub == S_PULL && tx_empty) && !(sub == S_PUSH && rx_full);
            OP_MEAS: ready = measuring && (pin_now != arg[5]);
            default: ready = beat_ok;
        endcase
    end
    assign step   = run && !restart && ready;
    assign retire = step && (is_out ? out_done : is_in ? (eop || last_step) : 1'b1);

    // ---- jump conditions ----
    reg taken;
    always @* begin
        case ({op[0], kind})
            4'h0: taken = 1'b1;
            4'h1: taken = (x != 8'd0);
            4'h2: taken = (y != 8'd0);
            4'h3: taken = p32[jmp_pin];
            4'h4: taken = ~p32[jmp_pin];
            4'h5: taken = z;
            4'h6: taken = ~z;
            4'h7: taken = ~tx_empty;
            4'h8: taken = (crc == residue);
            4'h9: taken = (crc != residue);
            4'hA: taken = ~p32[jmp_pin] & ~p32[jmp_hi];
            4'hB: taken = late;
            4'hC: taken = (x == 8'd0);
            4'hD: taken = stuff_err;
            4'hE: taken = flags[0];
            default: taken = flags[1];
        endcase
    end
    wire is_jmp = (op == OP_JMPA) || (op == OP_JMPB);
    wire [5:0] target = arg[5:0];
    wire unused_target = &{1'b0, target};  // the 32-word engines ignore the top bit

    // Flags are consumed by whoever waits on or branches on them.
    always @* begin
        flag_set = 4'd0;
        flag_clr = 4'd0;
        if (step && is_sys && sub == S_IRQ)         flag_set[arg[1:0]] = 1'b1;
        if (step && is_wait && kind == 3'd6)        flag_clr[arg[1:0]] = 1'b1;
        if (step && op == OP_JMPB && kind == 3'd6)  flag_clr[0] = 1'b1;
        if (step && op == OP_JMPB && kind == 3'd7)  flag_clr[1] = 1'b1;
    end

    // ---- pin writes ----
    // Returns {mask, value, oe_mask, oe}. Modes: 0 push-pull, 1 differential, 2 both, 3 open drain.
    function [47:0] drive(input [4:0] pin, input v, input [1:0] mode);
        reg [15:0] a, b, m, val;
        reg [7:0]  o;
        begin
            a = 16'd1 << pin;  // pins 16 and up are inputs, so they shift out to nothing
            b = (mode == 2'd1 || mode == 2'd2) ? (a << 1) : 16'd0;
            m = a | b;
            case (mode)
                2'd0:    val = v ? a : 16'd0;
                2'd1:    val = v ? a : b;
                2'd2:    val = v ? m : 16'd0;
                default: val = v ? (a & 16'hFF00) : 16'd0;
            endcase
            o = (mode == 2'd3 && v) ? 8'd0 : m[7:0];
            drive = {m, val, m[7:0], o};
        end
    endfunction

    wire main_we = step && (is_out || op == OP_SET);
    wire [1:0] main_mode = !is_out ? arg[7:6] : arg[6] ? 2'd1 : od ? 2'd3 : 2'd0;
    wire [47:0] md = main_we ? drive(arg[4:0], is_out ? level : arg[5], main_mode) : 48'd0;
    // Side-set moves a second pin (usually a clock) in the cycle the instruction completes.
    wire [47:0] sd = (retire && side_en) ? drive(side_pin, side_v, side_od ? 2'd3 : 2'd0) : 48'd0;

    assign wm = sd[47:32] | md[47:32];
    assign wv = (sd[31:16] & ~md[47:32]) | md[31:16];  // data wins if both name one pin
    assign om = sd[15:8] | md[15:8];
    assign ov = (sd[7:0] & ~md[15:8]) | md[7:0];

    // ---- FIFO strobes ----
    wire take_bit  = step && is_in && !eop && !stuff_pend;
    wire auto_push = take_bit && autopush && (isr_n == 3'd7);
    assign tx_pop  = (step && need_data && refill) || (step && is_sys && sub == S_PULL);
    assign rx_push = auto_push || (step && is_sys && sub == S_PUSH);
    assign rx_data = is_sys ? isr : isr_next;

    // ---- deadline monitor ----
    // Once on the beat, a beat that passes while I am busy elsewhere is a miss. Real waits re-anchor.
    wire ext_wait = (is_wait && !wait_ticks) || (op == OP_MEAS) ||
                    (is_sys && ((sub == S_PULL && tx_empty) || (sub == S_PUSH && rx_full)));
    wire consumed = wait_ticks || (onbeat && step);
    wire miss     = run && tick && armed && !ext_wait && !consumed;

    function [31:0] crc_step(input [31:0] c, input b, input [31:0] p);
        // Right-shifting on wire-order bits means this one line covers CRC-1 up to CRC-32.
        crc_step = {1'b0, c[31:1]} ^ ((c[0] ^ b) ? p : 32'd0);
    endfunction

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            {msb_first, autopull, autopush, od, stuff_en, stuff_same} <= 0;
            line <= 0; stuff_len <= 0; crc_inv <= 0; side_od <= 0; resync_en <= 0;
            jmp_pin <= 0; side_pin <= 0; resync_pin <= 0; crc_len <= 0; period <= 0;
            poly <= 0; crc_init <= 0; residue <= 0;
            pc <= 0; x <= 0; y <= 0; osr <= 0; isr <= 0; osr_n <= 0; isr_n <= 0; run_len <= 0;
            crc <= 0; t <= 0; cnt <= 0; z <= 0; last_bit <= 1; cur_bit <= 0; tx_level <= 0;
            rx_prev <= 0; mphase <= 0; armed <= 0; measuring <= 0;
            late <= 0; stuff_err <= 0; rx_ovf <= 0;
        end else begin
            if (cfg_we) begin
                case (cfg_addr)
                    5'd0: {stuff_same, stuff_en, line, od, autopush, autopull, msb_first} <= cfg_data;
                    5'd1: begin
                        resync_en <= cfg_data[7]; side_od <= cfg_data[6];
                        crc_inv <= cfg_data[5]; stuff_len <= cfg_data[2:0];
                    end
                    5'd2:  jmp_pin        <= cfg_data[4:0];
                    5'd3:  side_pin       <= cfg_data[4:0];
                    5'd4:  resync_pin     <= cfg_data[4:0];
                    5'd5:  crc_len        <= cfg_data[5:0];
                    5'd6:  period[7:0]    <= cfg_data;
                    5'd7:  period[15:8]   <= cfg_data;
                    5'd8:  period[23:16]  <= cfg_data;
                    5'd12: poly[7:0]      <= cfg_data;
                    5'd13: poly[15:8]     <= cfg_data;
                    5'd14: poly[23:16]    <= cfg_data;
                    5'd15: poly[31:24]    <= cfg_data;
                    5'd16: crc_init[7:0]  <= cfg_data;
                    5'd17: crc_init[15:8] <= cfg_data;
                    5'd18: crc_init[23:16]<= cfg_data;
                    5'd19: crc_init[31:24]<= cfg_data;
                    5'd20: residue[7:0]   <= cfg_data;
                    5'd21: residue[15:8]  <= cfg_data;
                    5'd22: residue[23:16] <= cfg_data;
                    5'd23: residue[31:24] <= cfg_data;
                    default: ;
                endcase
            end

            if (restart) begin
                pc <= 0; x <= 0; y <= 0; osr <= 0; isr <= 0; osr_n <= 0; isr_n <= 0; run_len <= 0;
                crc <= 0; t <= 0; cnt <= 0; z <= 0; last_bit <= 1; cur_bit <= 0; tx_level <= 0;
                rx_prev <= 0; mphase <= 0; armed <= 0; measuring <= 0;
                late <= 0; stuff_err <= 0; rx_ovf <= 0;
            end else begin
                // A new fault beats a simultaneous clear, so no miss can be lost.
                late      <= miss | (late & ~clr_status);
                rx_ovf    <= (auto_push & rx_full) | (rx_ovf & ~clr_status);
                stuff_err <= (step && is_in && !eop && stuff_pend && (in_bit == last_bit)) |
                             (stuff_err & ~clr_status);

                if (run) begin
                    // Re-timing the beat always drops the anchor, even if SYNC itself was on the beat.
                    if (do_sync || do_setp)                               armed <= 1'b0;
                    // MEAS ends when the pin says so, so it never anchors me even if it ends on a beat.
                    else if (tick && ((onbeat && step && op != OP_MEAS) || wait_ticks)) armed <= 1'b1;
                    else if (ext_wait)                                    armed <= 1'b0;

                    if (wait_ticks && tick) cnt <= ticks_done ? 6'd0 : cnt + 6'd1;

                    // MEAS times one whole pulse in clock cycles, starting from its leading edge.
                    if (op == OP_MEAS) begin
                        if (!measuring) begin
                            if (pin_now == arg[5] && pin_was != arg[5]) begin
                                measuring <= 1'b1; t <= 16'd1;
                            end
                        end else if (pin_now == arg[5]) begin
                            if (t != 16'hFFFF) t <= t + 16'd1;
                        end else begin
                            measuring <= 1'b0;
                        end
                    end
                end

                if (step) begin
                    case (op)
                        OP_JMPA: begin
                            if (kind == 3'd1 && x != 8'd0) x <= x - 8'd1;
                            if (kind == 3'd2 && y != 8'd0) y <= y - 8'd1;
                        end
                        OP_OUT: begin
                            mphase   <= manch & ~mphase;
                            tx_level <= level;
                            if (!half2) begin
                                cur_bit <= wire_bit;
                                if (stuff_en) begin run_len <= run_next; last_bit <= wire_bit; end
                                if (!stuff_pend) begin
                                    if (src_crc) begin
                                        crc <= crc >> 1;
                                    end else begin
                                        osr   <= msb_first ? {src_byte[6:0], 1'b0} : {1'b0, src_byte[7:1]};
                                        osr_n <= refill ? 4'd7 : (osr_n != 0) ? osr_n - 4'd1 : 4'd0;
                                        if (arg[5]) crc <= crc_step(crc, data_bit, poly);
                                    end
                                end
                            end
                            if (retire)      cnt <= 6'd0;
                            else if (!half2) cnt <= cnt_next;
                        end
                        OP_IN: begin
                            rx_prev <= pin_now;
                            if (!eop) begin
                                if (stuff_en) begin run_len <= run_next; last_bit <= in_bit; end
                                if (!stuff_pend) begin
                                    isr   <= isr_next;
                                    isr_n <= isr_n + 3'd1;
                                    if (arg[5]) crc <= crc_step(crc, in_bit, poly);
                                end
                            end
                            if (arg[6] && retire) z <= eop;
                            cnt <= retire ? 6'd0 : cnt_next;
                        end
                        OP_LDX: x <= arg[7:0];
                        OP_LDY: y <= arg[7:0];
                        OP_LDO: begin osr <= arg[7:0]; osr_n <= 4'd8; end
                        OP_CMP: z <= arg[8] ? ((isr & y) == arg[7:0]) : (isr == arg[7:0]);
                        OP_SYS: begin
                            case (sub)
                                S_PULL:    begin osr <= tx_head; osr_n <= 4'd8; end
                                S_PUSH:    isr_n <= 3'd0;
                                S_MOVXI:   x <= isr;
                                S_MOVOX:   begin osr <= x; osr_n <= 4'd8; end
                                S_MOVIT:   isr <= arg[0] ? t[15:8] : t[7:0];
                                S_CRCINIT: crc <= crc_init;
                                S_SETP:    period <= {t, 8'd0};
                                S_STUFF:   begin stuff_en <= arg[0]; run_len <= 3'd0; end
                                S_MOVXY:   x <= y;
                                S_LINE: begin
                                    tx_level <= arg[0]; rx_prev <= arg[0];
                                    run_len <= 3'd0; last_bit <= 1'b1; mphase <= 1'b0;
                                end
                                S_MOVYI:   y <= isr;
                                default: ;
                            endcase
                        end
                        default: ;
                    endcase
                end

                if (retire) pc <= (is_jmp && taken) ? target[AW-1:0] : pc + 1'b1;
            end
        end
    end

`ifdef FORMAL_ENGINE
    `include "engine_props.vh"
`endif
endmodule
