// SPDX-FileCopyrightText: 2026 Nihar Mahesh Jani
// SPDX-License-Identifier: Apache-2.0
// Per-instruction-class checks, in the spirit of ARM's ISA-Formal. Author: Nihar Mahesh Jani.
// Each one says what an instruction must have done by the next cycle, whatever came before it.
    reg f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;
    always @* if (!f_past) assume (!rst_n);
    always @(posedge clk) if (f_past) assume (rst_n);
    // The host only reconfigures an engine while restarting it, as host.py does.
    always @* assume (!cfg_we || restart);

    always @(posedge clk) if (f_past && rst_n && $past(rst_n) && !$past(restart)) begin
        if ($past(step && op == OP_LDX)) assert (x == $past(arg[7:0]));
        if ($past(step && op == OP_LDY)) assert (y == $past(arg[7:0]));
        if ($past(step && op == OP_LDO)) assert (osr == $past(arg[7:0]) && osr_n == 4'd8);
        if ($past(step && op == OP_CMP && !arg[8])) assert (z == ($past(isr) == $past(arg[7:0])));
        if ($past(step && op == OP_JMPA && kind == 3'd0)) assert (pc == $past(arg[AW-1:0]));
        if ($past(step && op == OP_JMPA && kind == 3'd1)) begin
            assert (x == ($past(x) == 0 ? 8'd0 : $past(x) - 8'd1));
            assert (pc == ($past(x) != 0 ? $past(arg[AW-1:0]) : $past(pc) + 1'b1));
        end
        if ($past(step && is_sys && sub == S_MOVXI)) assert (x == $past(isr));
        if ($past(step && is_sys && sub == S_PULL)) assert (osr == $past(tx_head) && osr_n == 4'd8);
        if (!$past(retire)) assert (pc == $past(pc));            // the program only moves on retire
        if ($past(late) && !$past(clr_status)) assert (late);    // a missed beat is never forgotten
        if ($past(miss)) assert (late);
    end

    always @* if (rst_n) begin
        // A beat instruction can only complete on a beat.
        if (step && onbeat && !wait_ticks && op != OP_MEAS) assert (tick);
        // Nothing touches a pin or a FIFO unless the engine is actually stepping.
        if (!step) assert (wm == 0 && om == 0 && !tx_pop && !rx_push);
        // Open drain never drives a bidirectional pin high.
        if (step && op == OP_SET && arg[7:6] == 2'd3 && !side_en) assert ((wv[7:0] & om) == 0);
        // I never pop an empty FIFO or push a full one by instruction.
        if (tx_pop) assert (!tx_empty);
        // The stuffer never lets a run grow past its configured length.
        if (stuff_len != 0) assert (run_len <= stuff_len);
    end
