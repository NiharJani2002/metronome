// SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
// SPDX-License-Identifier: Apache-2.0
// The theorem behind the assembler's "timing PROVEN". Author: Nihar Mahesh Jani.
// Feed the real engine ANY instruction stream that respects the budget: it must never be late.
`default_nettype none
module contract_top (input wire clk, input wire [23:0] pins);
    reg rst_n = 1'b0;
    always @(posedge clk) rst_n <= 1'b1;

    (* anyconst *) wire [10:0] period;          // 1 to 7.99 cycles per beat, fraction included
    always @* assume (period >= 11'd256);
    wire [3:0] budget = period[10:8] - 4'd1;    // floor(P) - 1 free cycles

    reg [1:0] boot = 0;                         // load the period, then run for ever
    always @(posedge clk) if (rst_n && boot != 2'd3) boot <= boot + 2'd1;
    wire running = (boot == 2'd3);
    wire cfg_we  = rst_n && (boot == 2'd0 || boot == 2'd1);
    wire [4:0] cfg_addr = boot == 2'd0 ? 5'd6 : 5'd7;
    wire [7:0] cfg_data = boot == 2'd0 ? period[7:0] : {5'd0, period[10:8]};

    (* anyseq *) wire [15:0] instr;
    wire [3:0] op = instr[15:12];
    wire onbeat = instr[11];
    wire [3:0] sub = instr[8:5];
    // Every straight-line instruction kind: jumps, set, loads, compare, moves, flags.
    wire plain = op == 4'h0 || op == 4'h1 || op == 4'h5 || op == 4'h6 || op == 4'h7 || op == 4'h8 ||
                 op == 4'h9 || (op == 4'hA && sub != 4'd1 && sub != 4'd2 && sub != 4'd7 && sub != 4'd8);
    wire shift = (op == 4'h3 || op == 4'h4) && onbeat;   // single or multi-bit shifts on the beat
    // Waits and measurements follow the outside world, so they give the anchor up.
    wire outside = (op == 4'hB) || (op == 4'h2 && instr[8:6] != 3'd5);
    wire ticks   = (op == 4'h2 && instr[8:6] == 3'd5);
    always @* assume (plain || shift || outside || ticks);

    reg [23:0] pins_d = 0;
    always @(posedge clk) pins_d <= pins;
    wire late;
    wire [4:0] pc;
    wire [15:0] wm, wv;
    wire [7:0] om, ov, rx_data;
    wire tx_pop, rx_push, serr, ovf;
    wire [3:0] fset, fclr;
    mtr_engine #(.AW(5)) dut (
        .clk(clk), .rst_n(rst_n), .run(running), .restart(1'b0), .pc(pc), .instr(instr),
        .pins(pins), .pins_d(pins_d), .wm(wm), .wv(wv), .om(om), .ov(ov),
        .tx_head(8'h55), .tx_empty(1'b0), .tx_pop(tx_pop), .rx_data(rx_data), .rx_push(rx_push),
        .rx_full(1'b0), .flags(4'd0), .flag_set(fset), .flag_clr(fclr),
        .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_data(cfg_data), .clr_status(1'b0),
        .late(late), .stuff_err(serr), .rx_ovf(ovf));

    // A beat instruction holds still until it completes, as real program memory would.
    reg        held = 0;
    reg [15:0] last_instr;
    wire [4:0] pc_now = pc;
    reg [4:0]  last_pc;
    reg        was_running = 0;
    always @(posedge clk) begin
        last_instr <= instr; last_pc <= pc_now; was_running <= running;
    end
    wire last_multi = last_instr[11] || last_instr[15:12] == 4'h2 || last_instr[15:12] == 4'hB;
    always @* if (was_running && pc == last_pc && last_multi) assume (instr == last_instr);

    // Mirror the assembler's state: am I anchored to the beat, and how many free cycles since?
    wire anchors = (onbeat && op != 4'hB) || ticks;  // completes on a beat
    wire drops   = outside && !anchors;              // hands timing to the outside world
    reg       anchored = 0;
    reg [3:0] free = 0;
    always @(posedge clk) if (running) begin
        if (anchors)       begin anchored <= 1'b1; free <= 4'd0; end
        else if (drops)    begin anchored <= 1'b0; free <= 4'd0; end
        else if (anchored) free <= free + 4'd1;
    end
    // Only the anchored stretches are limited, exactly like Program.check_contract().
    always @* if (running && anchored && free >= budget) assume (anchors || drops);

    always @* if (rst_n) assert (!late);
    always @(posedge clk) cover (running && $past(onbeat) && onbeat && !late && free == 0);
endmodule
