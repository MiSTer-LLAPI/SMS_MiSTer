// SPDX-License-Identifier: GPL-2.0-or-later
// SMS 2-button mapping preserves the original SMS LLAPI port. The optional
// MD3/MD6 mapping follows MiSTer-LLAPI/MegaDrive_MiSTer 9d00b8c6, not the
// outdated controller-ID examples in the 2019 protocol header.
module sms_llapi_decode (
    input wire [7:0] controller_type,
    input wire [7:0] buttons,
    input wire [3:0] hat_directions, // {up, down, left, right}
    input wire [1:0] emulated_type, // 0/3 SMS, 1 MD3, 2 MD6; user's OSD choice
    output reg [31:0] joy,
    output wire osd
);
    // Neither the original SMS driver nor this adapter requests controller
    // modes. Do not invent an analog-to-Dpad policy from unqueried modes.
    wire [3:0] directions = hat_directions;
    reg md_a, md_b, md_c, md_x, md_y, md_z;

    always @* begin
        // Same physical-pad layouts as the original MegaDrive LLAPI core.
        case (controller_type)
            8'd20, 8'd21, 8'd3, 8'd8, 8'd11: begin
                md_a = buttons[0]; md_b = buttons[1]; md_c = buttons[7];
                md_x = buttons[2]; md_y = buttons[3]; md_z = buttons[6];
            end
            8'd54: begin
                md_a = buttons[7]; md_b = buttons[0]; md_c = buttons[1];
                md_x = buttons[6]; md_y = buttons[2]; md_z = buttons[3];
            end
            default: begin
                md_a = buttons[2]; md_b = buttons[0]; md_c = buttons[1];
                md_x = buttons[6]; md_y = buttons[3]; md_z = buttons[7];
            end
        endcase

        joy = 32'd0;
        joy[3:0] = directions;
        joy[4] = buttons[0];
        joy[5] = buttons[1];
        joy[6] = buttons[5]; // SMS Pause / GG Start / System E button 3
        joy[7] = buttons[4]; // System E coin; identical width on both ports
        if (emulated_type == 2'd1 || emulated_type == 2'd2) begin
            joy[4] = md_b;
            joy[5] = md_c;
            // Upstream exposes MD Start separately from the SMS console NMI.
            // Pressing a physical MD Start must not also pause the console.
            joy[6] = 1'b0;
            joy[10] = md_a;
            joy[11] = buttons[5];
            joy[13] = md_x;
            joy[14] = md_y;
            joy[15] = md_z;
            joy[16] = buttons[4];
        end
        // No new reset/save-state shortcut is assigned implicitly. Those
        // upstream functions remain available through USB, keyboard and OSD.
    end

    assign osd = directions[2] && buttons[5] && buttons[0];
endmodule
