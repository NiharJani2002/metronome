// SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
// SPDX-License-Identifier: Apache-2.0
// Small byte FIFO between the SPI host and one engine. Author: Nihar Mahesh Jani.
`default_nettype none

module mtr_fifo #(parameter AW = 4) (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       flush,
    input  wire       push,
    input  wire [7:0] din,
    input  wire       pop,
    output wire [7:0] head,   // I expose the head combinationally so autopull costs no extra cycle
    output wire       empty,
    output wire       full
);
    reg [7:0]  mem [0:(1<<AW)-1];
    reg [AW:0] wp, rp;  // one extra wrap bit tells full apart from empty

    assign empty = (wp == rp);
    assign full  = (wp[AW] != rp[AW]) && (wp[AW-1:0] == rp[AW-1:0]);
    assign head  = mem[rp[AW-1:0]];

    wire do_push = push & ~full;
    wire do_pop  = pop & ~empty;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wp <= 0; rp <= 0;
        end else if (flush) begin
            wp <= 0; rp <= 0;
        end else begin
            if (do_push) wp <= wp + 1'b1;
            if (do_pop)  rp <= rp + 1'b1;
        end
    end

    // Data flops have no reset: they are only read after being written.
    always @(posedge clk) if (do_push) mem[wp[AW-1:0]] <= din;

`ifdef FORMAL_FIFO
    reg f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;
    always @* if (!f_past) assume (!rst_n);
    always @(posedge clk) if (f_past) assume (rst_n);

    wire [AW:0] f_count = wp - rp;
    // I follow one arbitrary byte through the queue; if it survives, every byte does.
    (* anyseq *) wire f_pick;
    reg        f_track = 1'b0;
    reg [7:0]  f_data;
    reg [AW:0] f_ahead;  // how many bytes must leave before mine
    always @(posedge clk) begin
        if (!rst_n || flush) f_track <= 0;
        else if (!f_track && f_pick && do_push) begin
            f_track <= 1; f_data <= din; f_ahead <= f_count - (do_pop ? 1'b1 : 1'b0);
        end else if (f_track && do_pop) begin
            if (f_ahead == 0) f_track <= 0; else f_ahead <= f_ahead - 1'b1;
        end
    end
    wire [AW:0] f_slot = rp + f_ahead;
    always @(posedge clk) if (f_past && rst_n) begin
        assert (f_count <= (1 << AW));
        assert (empty == (f_count == 0));
        assert (full == (f_count == (1 << AW)));
        if (f_track) begin
            assert (f_ahead < f_count);
            assert (mem[f_slot[AW-1:0]] == f_data);
            if (f_ahead == 0) assert (head == f_data);
        end
    end
`endif
endmodule
