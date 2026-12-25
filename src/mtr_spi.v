// SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
// SPDX-License-Identifier: Apache-2.0
// SPI mode-0 target: how the demo board's RP2350 loads programs. Author: Nihar Mahesh Jani.
// I oversample SCK with the system clock, so there is only one clock domain (keep SCK <= clk/10).
`default_nettype none

module mtr_spi (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        sck,      // already synchronised by the top level
    input  wire        mosi,
    input  wire        cs_n,
    output reg         miso,
    output reg         wr,       // one-cycle write strobe
    output reg  [14:0] waddr,
    output reg  [7:0]  wdata,
    output reg  [14:0] raddr,
    input  wire [7:0]  rdata,
    output wire        rd_take   // the byte at raddr is really being clocked out
);
    reg       sck_d, is_wr;
    reg [1:0] phase;   // 0 = address high, 1 = address low, 2 = data
    reg [2:0] nbit;
    reg [6:0] sin, sout;

    wire rise = sck & ~sck_d;
    wire fall = ~sck & sck_d;
    wire [7:0] byte_in = {sin, mosi};
    // FIFO ports do not auto-increment, so one burst can stream a whole packet.
    wire is_fifo = (raddr[14:2] == 13'h00C0);

    // I pop on the first clock of a byte, so a finished read never swallows an extra byte.
    assign rd_take = ~cs_n & rise & (phase == 2'd2) & ~is_wr & (nbit == 3'd0);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sck_d <= 0; is_wr <= 0; phase <= 0; nbit <= 0; sin <= 0; sout <= 0;
            miso <= 0; wr <= 0; waddr <= 0; wdata <= 0; raddr <= 0;
        end else begin
            sck_d <= sck;
            wr    <= 1'b0;
            if (cs_n) begin
                phase <= 0; nbit <= 0; miso <= 0;
            end else if (rise) begin
                sin  <= byte_in[6:0];
                nbit <= nbit + 3'd1;
                if (nbit == 3'd7) begin
                    case (phase)
                        2'd0: begin is_wr <= byte_in[7]; raddr[14:8] <= byte_in[6:0]; phase <= 2'd1; end
                        2'd1: begin raddr[7:0] <= byte_in; phase <= 2'd2; end
                        default: begin
                            if (is_wr) begin wr <= 1'b1; waddr <= raddr; wdata <= byte_in; end
                            if (!is_fifo) raddr <= raddr + 15'd1;
                        end
                    endcase
                end
            end else if (fall && phase == 2'd2 && !is_wr) begin
                if (nbit == 3'd0) begin miso <= rdata[7]; sout <= rdata[6:0]; end
                else              begin miso <= sout[6];  sout <= {sout[5:0], 1'b0}; end
            end
        end
    end
endmodule
