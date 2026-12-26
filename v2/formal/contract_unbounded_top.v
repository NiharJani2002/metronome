// SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
// SPDX-License-Identifier: Apache-2.0
// The timing rule, proven for all time by k-induction (not just the first 32 cycles).
// I leave the engine file untouched: the .sby script wires its internal registers to the f_ nets.
`default_nettype none
module contract_unbounded_top (input wire clk);
    reg rst_n = 1'b0;
    always @(posedge clk) rst_n <= 1'b1;

    // Any beat the hardware can express, 1 to 65535.996 cycles, with or without clock recovery.
    (* anyconst *) wire [23:0] period;
    (* anyconst *) wire        resync;
    (* anyconst *) wire [39:0] other_cfg;   // shift, stuffing, line code, pins: all arbitrary
    always @* assume (period[23:8] != 16'd0);
    always @* if (resync) assume (period[23:9] != 15'd0);
    wire [15:0] budget = (resync ? {1'b0, period[23:9]} : period[23:8]) - 16'd1;

    // Load the configuration over nine cycles, exactly through the engine's own write port.
    reg [3:0] boot = 0;
    always @(posedge clk) if (!rst_n) boot <= 0; else if (boot != 4'd9) boot <= boot + 4'd1;
    wire running = (boot == 4'd9);
    wire cfg_we  = rst_n && !running;
    reg [7:0] cfg_data;
    always @* case (boot)
        4'd0:    cfg_data = other_cfg[7:0];
        4'd1:    cfg_data = {resync, other_cfg[14:8]};
        4'd2:    cfg_data = other_cfg[23:16];
        4'd3:    cfg_data = other_cfg[31:24];
        4'd4:    cfg_data = other_cfg[39:32];
        4'd5:    cfg_data = {2'd0, other_cfg[13:8]};
        4'd6:    cfg_data = period[7:0];
        4'd7:    cfg_data = period[15:8];
        default: cfg_data = period[23:16];
    endcase

    // Everything the outside world controls is free to change every cycle.
    (* anyseq *) wire [15:0] instr;
    (* anyseq *) wire [23:0] pins, pins_d;
    (* anyseq *) wire [7:0]  tx_head;
    (* anyseq *) wire        tx_empty, rx_full;
    (* anyseq *) wire [3:0]  flags;

    wire [4:0] pc;
    wire late, tx_pop, rx_push, serr, ovf;
    wire [15:0] wm, wv;
    wire [7:0] om, ov, rx_data;
    wire [3:0] fset, fclr;
    mtr_engine #(.AW(5)) dut (
        .clk(clk), .rst_n(rst_n), .run(running), .restart(1'b0), .pc(pc), .instr(instr),
        .pins(pins), .pins_d(pins_d), .wm(wm), .wv(wv), .om(om), .ov(ov),
        .tx_head(tx_head), .tx_empty(tx_empty), .tx_pop(tx_pop), .rx_data(rx_data),
        .rx_push(rx_push), .rx_full(rx_full), .flags(flags), .flag_set(fset), .flag_clr(fclr),
        .cfg_we(cfg_we), .cfg_addr({1'b0, boot}), .cfg_data(cfg_data), .clr_status(1'b0),
        .late(late), .stuff_err(serr), .rx_ovf(ovf));

    // Taps into the engine, connected by the .sby script.
    (* keep *) wire        f_armed, f_retire, f_starve, f_resync;
    (* keep *) wire [23:0] f_acc, f_period;
    (* keep *) wire [15:0] f_t;

    wire [3:0] op  = instr[15:12];
    wire [3:0] sub = instr[8:5];
    wire onbeat     = instr[11];
    wire meas       = (op == 4'hB);
    wire ticks      = (op == 4'h2) && (instr[8:6] == 3'd5);
    wire pin_wait   = (op == 4'h2) && !ticks;
    wire retime     = (op == 4'hA) && (sub == 4'd7 || sub == 4'd8);   // sync, setp
    wire blocked    = (op == 4'hA) && ((sub == 4'd1 && tx_empty) || (sub == 4'd2 && rx_full));
    wire beat_work  = !blocked && !meas && (onbeat || ticks);        // consumes a beat
    wire outside    = meas || blocked || (pin_wait && !onbeat);      // the world sets the pace
    wire free_cycle = !beat_work && !outside;

    // The two things the rule cannot see: an underrun, and SETP choosing a faster beat.
    always @* assume (!f_starve);
    always @* if (op == 4'hA && sub == 4'd8) assume ({f_t, 8'd0} >= period);

    // The checker's state, mirrored: am I anchored to a beat, and how many free cycles since?
    reg        anchored = 0, waiting = 0, was_running = 0;
    reg [15:0] free = 0;
    reg [15:0] last_instr = 0;
    reg [4:0]  last_pc = 0;
    always @(posedge clk) begin
        last_instr <= instr; last_pc <= pc; was_running <= running;
        waiting <= running && beat_work && !f_retire;
        if (!rst_n) begin anchored <= 0; free <= 0; end
        else if (running) begin
            if (retime && f_retire)          begin anchored <= 0; free <= 0; end
            else if (beat_work)              begin anchored <= 1; free <= 0; end
            else if (outside)                begin anchored <= 0; free <= 0; end
            else if (anchored)               free <= free + 16'd1;
        end
    end
    // Program memory: the same address gives the same word.
    always @* if (was_running && pc == last_pc) assume (instr == last_instr);

    // THE RULE: once anchored, at most `budget` free cycles before the next beat.
`ifdef OLD_RULE
    // What sw/mtrasm.py assumes: sync and setp cost nothing. The proof must FAIL with this.
    always @* if (running && anchored && free >= budget) assume (!free_cycle || retime);
`else
    always @* if (running && anchored && free >= budget) assume (!free_cycle);
`endif

    // ---- the theorem, then the invariants that let induction close ----
    wire [32:0] bound = (resync ? {10'd0, f_period[23:1]} : 33'd0) + 33'd255 + {9'd0, free, 8'd0};
    always @* if (rst_n) begin
        assert (!late);                                   // the theorem
        if (boot >= 4'd2) assert (f_resync == resync);
        if (boot >= 4'd7 && !running) assert (f_period[7:0] == period[7:0]);
        if (boot >= 4'd8 && !running) assert (f_period[15:8] == period[15:8]);
        if (!running) assert (!f_armed && f_acc == 0 && !anchored && !waiting && !was_running);
        if (running) begin
            assert (f_period >= period);
            assert (f_acc < f_period);
            if (f_armed) assert (anchored);
            if (anchored) assert (free <= budget);
            if (f_armed && !waiting) assert ({9'd0, f_acc} <= bound);
            if (waiting) assert (was_running && pc == last_pc && (last_instr[11] ||
                                 (last_instr[15:12] == 4'h2 && last_instr[8:6] == 3'd5)));
        end
    end
    // Non-vacuity: the budget really does get used up, between real beats.
    always @(posedge clk) cover (running && f_armed && budget == 16'd3 && free == 16'd3 && !waiting);
endmodule
