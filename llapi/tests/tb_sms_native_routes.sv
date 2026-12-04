// SPDX-License-Identifier: GPL-2.0-or-later
// Tests actual expressions and the paddle block extracted from SMS.sv.
`timescale 1ns/1ps
module tb_sms_native_routes;
    reg clk_sys=0;
    always #5 clk_sys=!clk_sys;
    reg [1:0] userio_mode=0,gun_mode=0;
    wire userio_llapi=userio_mode==3;
    reg paddle_en=0;
    reg [31:0] usb_joy_0=0,usb_joy_1=0,joy_0=0,joy_1=0;
    reg [7:0] joy0_x=8'h17,joy0_y=8'h36,joy1_x=8'ha2,joy1_y=8'hc5;
    reg [7:0] before_a=0,before_b=0;
    reg [3:0] paddle_0_nib=4'hd,paddle_1_nib=4'h3;
    reg paddle_0_tr=0,paddle_1_tr=1;
    wire [7:0] gun_x,gun_y,gun_buttons,joya,joyb;
    sms_native_routes_from_top dut(.*);
    reg [7:0] expected_a,expected_b;
    integer checks=0,fixtures=0;

    task automatic check(input logic condition,input string description);
        checks=checks+1;
        if(condition!==1'b1)
            $fatal(1,"SMS native routes: %s mode=%0d gun=%0d paddle=%b a=%h b=%h",
                   description,userio_mode,gun_mode,paddle_en,joya,joyb);
    endtask

    initial begin
        for(integer mode=0;mode<4;mode=mode+1)
        for(integer connection=0;connection<4;connection=connection+1)
        for(integer swap=0;swap<2;swap=swap+1)
        for(integer paddle=0;paddle<2;paddle=paddle+1)
        for(integer gun=0;gun<4;gun=gun+1)
        for(integer buttons=0;buttons<4;buttons=buttons+1)begin
            @(negedge clk_sys);
            userio_mode=mode;gun_mode=gun;paddle_en=paddle;
            usb_joy_0=32'h40000081 | ((buttons & 1)<<4);
            usb_joy_1=32'h80000026 | ((buttons & 2)<<3);
            joy_0=usb_joy_0;joy_1=usb_joy_1;
            // Distinct digital LLAPI words deliberately disagree with the
            // physical USB trigger bits. Allocation matches the bridge.
            if(mode==3)case(connection)
                1:begin joy_0=32'h42 | ((~buttons & 1)<<4);joy_1=usb_joy_0;end
                2:joy_1=32'h45 | ((~buttons & 2)<<3);
                3:begin joy_0=32'h42 | ((~buttons & 1)<<4);joy_1=32'h45 | ((~buttons & 2)<<3);end
                default:begin end
            endcase
            before_a=swap ? ~joy_1[7:0] : ~joy_0[7:0];
            before_b=swap ? ~joy_0[7:0] : ~joy_1[7:0];
            // A native SNAC input may differ from both USB and LLAPI. The
            // overlay must retain upstream behavior in USERIO mode 1.
            if(mode==1)begin
                if(swap)before_b=8'ha9;else before_a=8'ha9;
            end
            expected_a=before_a;expected_b=before_b;
            if(paddle)begin
                // Paddle nibble pin order comes from the unchanged upstream
                // interface, with Fire1 at bit4 and handshake at bit5.
                expected_a={before_a[7:6],paddle_0_tr,
                            mode==3 ? ~usb_joy_0[4] : before_a[4],
                            paddle_0_nib[0],paddle_0_nib[1],paddle_0_nib[2],paddle_0_nib[3]};
                expected_b={before_b[7:6],paddle_1_tr,
                            mode==3 ? ~usb_joy_1[4] : before_b[4],
                            paddle_1_nib[0],paddle_1_nib[1],paddle_1_nib[2],paddle_1_nib[3]};
            end
            @(posedge clk_sys);#1;
            check(gun_x===(gun[0] ? joy0_x : joy1_x) && gun_y===(gun[0] ? joy0_y : joy1_y),
                  "lightgun uses the selected physical USB axes");
            check(gun_buttons===(gun[0] ? usb_joy_0[7:0] : usb_joy_1[7:0]),
                  "lightgun trigger shares USB source with axes despite LLAPI/Swap");
            check(joya===expected_a && joyb===expected_b,
                  "paddle Fire1 uses its axis USB index in LLAPI and preserves all other native routing");
            fixtures=fixtures+1;
        end
        check(fixtures==1024,"non-vacuous modes/allocations/Swap/paddle/gun/buttons coverage");
        $display("PASS SMS native routes: %0d fixtures, %0d assertions; all USERIO modes/LLAPI allocations/Swap/gun USB pairing/paddle Fire1/native isolation",fixtures,checks);
        $finish;
    end
    initial begin #20000;$fatal(1,"SMS native routes timeout");end
endmodule
