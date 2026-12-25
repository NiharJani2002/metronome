// SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
// SPDX-License-Identifier: Apache-2.0
// Metronome: a four-engine protocol emulator for Tiny Tapeout (IHP CMOS5L).
// Author: Nihar Mahesh Jani.
`default_nettype none

module tt_um_niharjani_metronome (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    localparam NE = 4;        // engines
    localparam AW0 = 6;       // engine 0 gets 64 program words for the long protocols
    localparam AW  = 5;       // engines 1-3 get 32; four lots of 64 would not route comfortably
    localparam TX0_AW = 6;    // engine 0 holds a full 60-byte Ethernet frame
    localparam TX_AW  = 4;
    localparam RX_AW  = 4;

    // Two flops on every input, because pins change whenever they like.
    reg [7:0] ui_m, ui_s, uio_m, uio_s;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin ui_m <= 0; ui_s <= 0; uio_m <= 0; uio_s <= 0; end
        else begin ui_m <= ui_in; ui_s <= ui_m; uio_m <= uio_in; uio_s <= uio_m; end
    end

    reg  [6:0] uo_q;
    reg  [7:0] uio_q, oe_q;
    wire       miso;
    wire [23:0] pins = {ui_s, miso, uo_q, uio_s};
    reg  [23:0] pins_d;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) pins_d <= 0; else pins_d <= pins;

    // ---- host port: ui_in[5]=CS_n, ui_in[6]=SCK, ui_in[7]=MOSI, uo_out[7]=MISO ----
    wire        wr, rd_take;
    wire [14:0] waddr, raddr;
    wire [7:0]  wdata;
    reg  [7:0]  rdata;
    mtr_spi u_spi (
        .clk(clk), .rst_n(rst_n), .cs_n(ui_s[5]), .sck(ui_s[6]), .mosi(ui_s[7]), .miso(miso),
        .wr(wr), .waddr(waddr), .wdata(wdata), .raddr(raddr), .rdata(rdata), .rd_take(rd_take)
    );

    wire wr_imem = wr && (waddr[14:9] == 6'd0);
    wire wr_cfg  = wr && (waddr[14:7] == 8'h04);
    wire wr_fifo = wr && (waddr[14:2] == 13'h00C0);
    wire wr_ctl  = wr && (waddr[14:4] == 11'h031);

    reg [NE-1:0] run_en;
    reg [3:0]    flags;
    reg [7:0]    imem_lo;  // low byte waits here until its high byte arrives
    wire [NE-1:0] restart = (wr_ctl && waddr[3:0] == 4'h1) ? wdata[NE-1:0] : {NE{1'b0}};
    wire [NE-1:0] clr     = (wr_ctl && waddr[3:0] == 4'h2) ? wdata[NE-1:0] : {NE{1'b0}};

    wire [15:0] wm [0:NE-1], wv [0:NE-1];
    wire [7:0]  om [0:NE-1], ov [0:NE-1], rx_head [0:NE-1];
    wire [3:0]  fset [0:NE-1], fclr [0:NE-1];
    wire [NE-1:0] late, serr, ovf, tx_full, rx_empty;

    genvar e;
    generate for (e = 0; e < NE; e = e + 1) begin : g_eng
        // Each engine owns its program memory, so engines can never steal cycles from each other.
        localparam EAW = (e == 0) ? AW0 : AW;
        reg [15:0] imem [0:(1<<EAW)-1];
        wire [EAW-1:0] pc;
        always @(posedge clk)
            if (wr_imem && waddr[8:7] == e && waddr[0]) imem[waddr[EAW:1]] <= {wdata, imem_lo};

        wire [7:0] tx_head, rx_data;
        wire tx_empty, tx_pop, rx_push, rx_full;
        mtr_fifo #(.AW(e == 0 ? TX0_AW : TX_AW)) u_tx (
            .clk(clk), .rst_n(rst_n), .flush(restart[e]),
            .push(wr_fifo && waddr[1:0] == e), .din(wdata),
            .pop(tx_pop), .head(tx_head), .empty(tx_empty), .full(tx_full[e])
        );
        mtr_fifo #(.AW(RX_AW)) u_rx (
            .clk(clk), .rst_n(rst_n), .flush(restart[e]),
            .push(rx_push), .din(rx_data),
            .pop(rd_take && raddr[14:2] == 13'h00C0 && raddr[1:0] == e),
            .head(rx_head[e]), .empty(rx_empty[e]), .full(rx_full)
        );
        mtr_engine #(.AW(EAW)) u_engine (
            .clk(clk), .rst_n(rst_n), .run(run_en[e] & ena), .restart(restart[e]),
            .pc(pc), .instr(imem[pc]), .pins(pins), .pins_d(pins_d),
            .wm(wm[e]), .wv(wv[e]), .om(om[e]), .ov(ov[e]),
            .tx_head(tx_head), .tx_empty(tx_empty), .tx_pop(tx_pop),
            .rx_data(rx_data), .rx_push(rx_push), .rx_full(rx_full),
            .flags(flags), .flag_set(fset[e]), .flag_clr(fclr[e]),
            .cfg_we(wr_cfg && waddr[6:5] == e), .cfg_addr(waddr[4:0]), .cfg_data(wdata),
            .clr_status(clr[e]), .late(late[e]), .stuff_err(serr[e]), .rx_ovf(ovf[e])
        );
    end endgenerate

    // ---- merge pin writes: if two engines hit one pin in one cycle, the higher number wins ----
    reg [15:0] val_n;
    reg [7:0]  oe_n;
    integer i;
    always @* begin
        val_n = {1'b0, uo_q, uio_q};
        oe_n  = oe_q;
        for (i = 0; i < NE; i = i + 1) begin
            val_n = (val_n & ~wm[i]) | wv[i];
            oe_n  = (oe_n & ~om[i]) | ov[i];
        end
    end

    // The host raises flags at 0x316 and acknowledges them at 0x317.
    wire [3:0] host_set = (wr_ctl && waddr[3:0] == 4'h6) ? wdata[3:0] : 4'd0;
    wire [3:0] host_clr = (wr_ctl && waddr[3:0] == 4'h7) ? wdata[3:0] : 4'd0;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            uo_q <= 0; uio_q <= 0; oe_q <= 0; run_en <= 0; flags <= 0; imem_lo <= 0;
        end else begin
            uo_q  <= val_n[14:8];
            uio_q <= val_n[7:0];
            oe_q  <= oe_n;
            flags <= (flags & ~(fclr[0] | fclr[1] | fclr[2] | fclr[3] | host_clr))
                     | fset[0] | fset[1] | fset[2] | fset[3] | host_set;
            if (wr_ctl && waddr[3:0] == 4'h0) run_en <= wdata[NE-1:0];
            if (wr_imem && !waddr[0]) imem_lo <= wdata;
        end
    end

    // ---- host reads ----
    always @* begin
        rdata = 8'h00;
        // An empty FIFO reads as zero, never as whatever its flops powered up with.
        if (raddr[14:2] == 13'h00C0) rdata = rx_empty[raddr[1:0]] ? 8'h00 : rx_head[raddr[1:0]];
        else if (raddr[14:4] == 11'h031) begin
            case (raddr[3:0])
                4'h0: rdata = {4'd0, run_en};
                4'h2: rdata = {serr, late};
                4'h3: rdata = {~rx_empty, ~tx_full};
                4'h4: rdata = {4'd0, ovf};
                4'h5: rdata = 8'h4D;  // ID byte, 'M' for Metronome
                4'h6: rdata = {4'd0, flags};
                default: rdata = 8'h00;
            endcase
        end
    end

    assign uo_out  = {miso, uo_q};
    assign uio_out = uio_q;
    assign uio_oe  = oe_q;
endmodule
