// SPDX-License-Identifier: GPL-2.0-or-later
// Two independent LLAPI 1.2 serial ports, coherent clock-domain transfer and
// original LLAPI/USB player ordering. Swap is performed by upstream SMS.sv.
module sms_llapi_bridge (
    input wire clk_50, clk_sys,
    input wire reset, selected, osd_open, vblank,
    input wire [6:0] user_in,
    output wire [6:0] user_out,
    input wire [1:0] emulated_type_0, emulated_type_1,
    input wire [31:0] usb_joy_0, usb_joy_1, usb_joy_2, usb_joy_3,
    output reg [31:0] joy_0, joy_1, joy_2, joy_3,
    output wire osd,
    output wire [1:0] connected
);
    wire reset_request = reset || !selected || osd_open;
    reg [1:0] reset_50_pipe = 2'b11, reset_sys_pipe = 2'b11;
    always @(posedge clk_50 or posedge reset_request)
        if (reset_request) reset_50_pipe <= 2'b11;
        else reset_50_pipe <= {reset_50_pipe[0], 1'b0};
    always @(posedge clk_sys or posedge reset_request)
        if (reset_request) reset_sys_pipe <= 2'b11;
        else reset_sys_pipe <= {reset_sys_pipe[0], 1'b0};
    wire reset_50 = reset_50_pipe[1];
    wire reset_sys = reset_sys_pipe[1];

    (* async_reg = "true" *) reg vblank_meta, vblank_sync;
    always @(posedge clk_50 or posedge reset_50) begin
        if (reset_50) begin vblank_meta <= 0; vblank_sync <= 0; end
        else begin vblank_meta <= vblank; vblank_sync <= vblank_meta; end
    end

    wire [1:0] latch_out, data_out, mapped_osd;
    wire [31:0] mapped_joy [0:1];
    // Both unused pins are explicitly released. The BlisSTer OSD LED is
    // driven only while the top-level User I/O mux selects LLAPI.
    assign user_out = {1'b1, data_out[1], latch_out[1], 1'b1,
                       osd_open, data_out[0], latch_out[0]};

    genvar i;
    generate for (i = 0; i < 2; i = i + 1) begin: port
        wire [7:0] controller_type;
        wire [31:0] buttons;
        wire valid_50, update_50, valid_sys;
        wire [19:0] snapshot;
        llapi_controller_port #(.EXTENDED_POLL_ACK(i == 0)) transport (
            .CLK_50M(clk_50), .ENABLE(!reset_50), .LLAPI_SYNC(vblank_sync),
            .IO_LATCH_IN(user_in[i == 0 ? 0 : 4]), .IO_LATCH_OUT(latch_out[i]),
            .IO_DATA_IN(user_in[i == 0 ? 1 : 5]), .IO_DATA_OUT(data_out[i]),
            .LLAPI_EN(), .LLAPI_TYPE(controller_type), .LLAPI_MODES(),
            .LLAPI_BUTTONS(buttons), .LLAPI_ANALOG(),
            .LLAPI_VALID(valid_50), .LLAPI_UPDATE(update_50)
        );
        // Exactly the changing fields consumed by SMS and MD pad emulation:
        // controller type, eight buttons and four strict-HAT directions.
        llapi_snapshot_cdc #(.WIDTH(20)) mailbox (
            .src_clk(clk_50), .src_reset(reset_50),
            .src_valid(valid_50), .src_update(update_50),
            .src_data({controller_type, buttons[7:0], buttons[27:24]}),
            .dst_clk(clk_sys), .dst_reset(reset_sys),
            .dst_valid(valid_sys), .dst_update(), .dst_data(snapshot)
        );
        sms_llapi_decode decode (
            .controller_type(snapshot[19:12]),
            .buttons(snapshot[11:4]), .hat_directions(snapshot[3:0]),
            .emulated_type(i == 0 ? emulated_type_0 : emulated_type_1),
            .joy(mapped_joy[i]), .osd(mapped_osd[i])
        );
        assign connected[i] = valid_sys && !reset_sys;
    end endgenerate

    always @* begin
        case (connected)
            2'b11: begin
                joy_0 = mapped_joy[0]; joy_1 = mapped_joy[1];
                joy_2 = usb_joy_0; joy_3 = usb_joy_1;
            end
            2'b01: begin
                joy_0 = mapped_joy[0]; joy_1 = usb_joy_0;
                joy_2 = usb_joy_1; joy_3 = usb_joy_2;
            end
            2'b10: begin
                joy_0 = usb_joy_0; joy_1 = mapped_joy[1];
                joy_2 = usb_joy_1; joy_3 = usb_joy_2;
            end
            default: begin
                joy_0 = usb_joy_0; joy_1 = usb_joy_1;
                joy_2 = usb_joy_2; joy_3 = usb_joy_3;
            end
        endcase
    end
    assign osd = |(mapped_osd & connected);
endmodule
