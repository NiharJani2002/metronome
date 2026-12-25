// SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
// SPDX-License-Identifier: Apache-2.0
// Metronome timebase. Author: Nihar Mahesh Jani.
// I count in 16.8 fixed point, so awkward rates like 115200 baud stay exact on average.
`default_nettype none

module mtr_timebase (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run,
    input  wire [23:0] period,     // clock cycles per beat, times 256
    input  wire        load_full,  // next beat lands one full period from now
    input  wire        load_half,  // next beat lands half a period from now (mid-bit)
    output wire        tick
);
    reg  [23:0] acc;
    // Anything under one cycle is clamped, otherwise the accumulator would run away.
    wire [23:0] p    = (period[23:8] == 16'd0) ? 24'h000100 : period;
    wire [24:0] accn = {1'b0, acc} + 25'd256;
    wire [24:0] diff = accn - {1'b0, p};

    assign tick = run & ~diff[24];  // beat fires when accn >= p

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)         acc <= 24'd0;
        else if (load_full) acc <= 24'd0;
        else if (load_half) acc <= {1'b0, p[23:1]};
        // I keep the remainder after a beat, so fractional error never builds up.
        else if (run)       acc <= tick ? diff[23:0] : accn[23:0];
    end

`ifdef FORMAL_TIMEBASE
    // This is the theorem my timing contract stands on: beats are floor(P) to ceil(P) cycles apart.
    reg f_past = 1'b0;
    reg [23:0] f_since = 24'd0;  // cycles since the last beat
    reg        f_seen  = 1'b0;   // true once one beat has happened
    always @(posedge clk) f_past <= 1'b1;
    always @* if (!f_past) assume (!rst_n);
    always @(posedge clk) begin
        assume (run);
        assume (!load_full && !load_half);
        assume (period[23:16] == 8'd0);
        if (f_past) begin
            assume (rst_n);
            assume ($stable(period));
        end
        if (!rst_n)    begin f_since <= 0; f_seen <= 0; end
        else if (tick) begin f_since <= 0; f_seen <= 1; end
        else           f_since <= f_since + 1;
    end
    wire [32:0] f_elapsed = {1'b0, f_since, 8'd0};
    always @(posedge clk) if (f_past && rst_n) begin
        assert (acc < p);
        assert ({9'd0, acc} >= f_elapsed);
        if (f_seen) assert ({9'd0, acc} - f_elapsed < 33'd256);
        if (tick)   assert (f_elapsed < {9'd0, p});                      // never later than ceil(P)
        if (tick && f_seen) assert (f_elapsed + 33'd256 + 33'd255 >= {9'd0, p});  // never earlier than floor(P)
    end
`endif
endmodule
