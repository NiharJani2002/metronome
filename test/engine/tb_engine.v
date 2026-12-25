// SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
// SPDX-License-Identifier: Apache-2.0
// Bare engine wrapper for lockstep testing against sw/golden.py. Author: Nihar Mahesh Jani.
`default_nettype none
`timescale 1ns / 1ps
module tb_engine;
    reg clk, rst_n, run, restart, tx_empty, rx_full, cfg_we, clr_status;
    reg [15:0] instr;
    reg [23:0] pins, pins_d;
    reg [7:0]  tx_head, cfg_data;
    reg [4:0]  cfg_addr;
    reg [3:0]  flags;
    wire [4:0] pc;
    wire [15:0] wm, wv;
    wire [7:0] om, ov, rx_data;
    wire tx_pop, rx_push, late, stuff_err, rx_ovf;
    wire [3:0] flag_set, flag_clr;
    mtr_engine #(.AW(5)) dut (.*);
endmodule
