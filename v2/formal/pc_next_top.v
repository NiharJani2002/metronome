// SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
// SPDX-License-Identifier: Apache-2.0
// The one new signal: pc_next really is next cycle's pc, so an SRAM addressed by it is on time.
`default_nettype none
module pc_next_top (
    input wire clk, run, restart, tx_empty, rx_full, cfg_we, clr_status,
    input wire [15:0] instr, input wire [23:0] pins, pins_d, input wire [7:0] tx_head, cfg_data,
    input wire [4:0] cfg_addr, input wire [3:0] flags
);
    reg rst_n = 1'b0;
    always @(posedge clk) rst_n <= 1'b1;
    wire [5:0] pc, pc_next;
    wire [15:0] wm, wv; wire [7:0] om, ov, rx_data; wire [3:0] fset, fclr;
    wire tx_pop, rx_push, late, serr, ovf;
    mtr_engine_nx #(.AW(6)) dut (
        .clk(clk), .rst_n(rst_n), .run(run), .restart(restart), .pc(pc), .pc_next(pc_next), .instr(instr),
        .pins(pins), .pins_d(pins_d), .wm(wm), .wv(wv), .om(om), .ov(ov), .tx_head(tx_head),
        .tx_empty(tx_empty), .tx_pop(tx_pop), .rx_data(rx_data), .rx_push(rx_push), .rx_full(rx_full),
        .flags(flags), .flag_set(fset), .flag_clr(fclr), .cfg_we(cfg_we), .cfg_addr(cfg_addr),
        .cfg_data(cfg_data), .clr_status(clr_status), .late(late), .stuff_err(serr), .rx_ovf(ovf));
    reg f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;
    always @(posedge clk) if (f_past && rst_n && $past(rst_n)) assert (pc == $past(pc_next));
endmodule
