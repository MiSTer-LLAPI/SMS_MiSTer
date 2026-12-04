// SPDX-License-Identifier: GPL-2.0-or-later
// Exercises the production serial engines, adapter, CDC and four-slot USB mux.
// Only external open-drain wire pins and the bridge's public inputs are driven.
`timescale 1ps/1ps
module tb_sms_serial_bridge #(parameter integer CORE_HALF_PS=9311);
    reg clk_50=0,clk_sys=0,reset=1,selected=0,osd_open=0,vblank=0;
    always #10000 clk_50=!clk_50;
    always #(CORE_HALF_PS) clk_sys=!clk_sys;
    wire [6:0] user_out,user_in;
    wire p0_latch,p0_data,p1_latch,p1_data;
    assign user_in=user_out & {1'b1,p1_data,p1_latch,2'b11,p0_data,p0_latch};
    reg [1:0] emulated_type_0=0,emulated_type_1=0;
    reg [31:0] usb_joy_0=32'ha00fffff,usb_joy_1=32'hc0055aa5;
    reg [31:0] usb_joy_2=32'h50010203,usb_joy_3=32'h8a010203;
    wire [31:0] joy_0,joy_1,joy_2,joy_3;
    wire osd;
    wire [1:0] connected;
    sms_llapi_bridge dut(.*);
    llapi_test_peer peer0(.clk(clk_50),.host_latch(user_out[0]),.host_data(user_out[1]),
        .release_latch(p0_latch),.release_data(p0_data));
    llapi_test_peer peer1(.clk(clk_50),.host_latch(user_out[4]),.host_data(user_out[5]),
        .release_latch(p1_latch),.release_data(p1_data));

    integer checks=0,atomic_checks=0,completed_reports=0,requested_reports=0;
    reg [3:0] connection_states_seen=0;
    reg monitor=0,allow_osd=0,pending0=0,pending1=0;
    reg [31:0] old0=0,old1=0,next0=0,next1=0;
    reg run0=0,run1=0,busy0=0,busy1=0;
    reg [103:0] feed0=0,feed1=0,active0=0,active1=0;
    integer revision0=0,revision1=0,active_revision0=0,active_revision1=0;
    integer done_revision0=-1,done_revision1=-1;

    // A real attached adapter continues replying while the other port is
    // enumerating. One-shot peers would create an artificial unplug timeout.
    initial forever begin
        wait(run0);busy0=1;active0=feed0;active_revision0=revision0;
        peer0.exchange(active0);
        busy0=0;done_revision0=active_revision0;completed_reports=completed_reports+1;
        @(negedge clk_50);
    end
    initial forever begin
        wait(run1);busy1=1;active1=feed1;active_revision1=revision1;
        peer1.exchange(active1);
        busy1=0;done_revision1=active_revision1;completed_reports=completed_reports+1;
        @(negedge clk_50);
    end

    function automatic [103:0] frame(input [7:0] id,input [23:0] keys,
                                    input [7:0] hat,input [7:0] x,input [7:0] y);
        frame={hat,48'h17365879abcd,y,x,keys,id};
    endfunction
    task automatic ticks(input integer n);repeat(n)@(negedge clk_50);endtask
    task automatic stop0;run0=0;wait(!busy0);endtask
    task automatic stop1;run1=0;wait(!busy1);endtask
    task automatic stop_both;
        fork stop0();stop1();join
    endtask
    task automatic check(input logic condition,input string description);
        checks=checks+1;
        if(condition!==1'b1)
            $fatal(1,"SMS serial: %s conn=%b joys=%h/%h/%h/%h",description,connected,joy_0,joy_1,joy_2,joy_3);
    endtask
    task automatic pins_released;
        check((user_out & 7'h7b)===7'h7b,"latch/data and unused pins released");
    endtask
    task automatic bank(input [1:0] expected_connected);
        check(connected===expected_connected,"expected connection ownership");
        case(expected_connected)
            2'b00:check(joy_0===usb_joy_0 && joy_1===usb_joy_1 && joy_2===usb_joy_2 && joy_3===usb_joy_3,
                        "all four full-width USB slots when LLAPI absent");
            2'b01:check(joy_0===old0 && joy_1===usb_joy_0 && joy_2===usb_joy_1 && joy_3===usb_joy_2,
                        "P1 LLAPI and ordered USB slots");
            2'b10:check(joy_0===usb_joy_0 && joy_1===old1 && joy_2===usb_joy_1 && joy_3===usb_joy_2,
                        "P2 alone stays player2 with USB player1");
            2'b11:check(joy_0===old0 && joy_1===old1 && joy_2===usb_joy_0 && joy_3===usb_joy_1,
                        "both LLAPI players and ordered USB slots");
        endcase
    endtask
    // At every unrelated core clock edge each connected output must be an
    // entire old/new report; the other slots must be exact current USB words.
    always @(negedge clk_sys) begin
        if(monitor) begin
            case(connected)
                2'b00:begin
                    check(joy_0===usb_joy_0 && joy_1===usb_joy_1 && joy_2===usb_joy_2 && joy_3===usb_joy_3,
                          "atomic absent-controller USB routing");
                end
                2'b01:begin
                    check(joy_0===old0 || (pending0 && joy_0===next0),"coherent P1 report");
                    check(joy_1===usb_joy_0 && joy_2===usb_joy_1 && joy_3===usb_joy_2,"atomic P1 USB routing");
                end
                2'b10:begin
                    check(joy_1===old1 || (pending1 && joy_1===next1),"coherent P2 report");
                    check(joy_0===usb_joy_0 && joy_2===usb_joy_1 && joy_3===usb_joy_2,"atomic P2 USB routing");
                end
                2'b11:begin
                    check(joy_0===old0 || (pending0 && joy_0===next0),"coherent P1 identity/buttons/HAT");
                    check(joy_1===old1 || (pending1 && joy_1===next1),"coherent P2 identity/buttons/HAT");
                    check(joy_2===usb_joy_0 && joy_3===usb_joy_1,"atomic two-controller USB routing");
                end
                default:$fatal(1,"Unknown connection ownership");
            endcase
            check(user_out[6]===1'b1 && user_out[3]===1'b1,"unused USER_IO pins never driven low");
            if(osd && !allow_osd) $fatal(1,"Spurious OSD chord");
            connection_states_seen[connected]=1'b1;
            atomic_checks=atomic_checks+1;
        end
    end
    task automatic report0(input [103:0] payload,input [31:0] wanted,input bit valid);
        next0=wanted;pending0=1;
        feed0=payload;revision0=revision0+1;run0=1;
        wait(done_revision0>=revision0);ticks(10);
        check(connected[0]===valid,"P1 valid status reaches core clock domain");
        if(valid)check(joy_0===wanted,"P1 exact output from complete serial report");
        old0=valid ? wanted : 0;pending0=0;
        requested_reports=requested_reports+1;
    endtask
    task automatic report1(input [103:0] payload,input [31:0] wanted,input bit valid);
        next1=wanted;pending1=1;
        feed1=payload;revision1=revision1+1;run1=1;
        wait(done_revision1>=revision1);ticks(10);
        check(connected[1]===valid,"P2 valid status reaches core clock domain");
        if(valid)check(joy_1===wanted,"P2 exact output from complete serial report");
        old1=valid ? wanted : 0;pending1=0;
        requested_reports=requested_reports+1;
    endtask

    initial begin
        ticks(8);bank(0);pins_released();
        reset=0;ticks(50);bank(0);pins_released();
        selected=1;monitor=1;
        fork
            report0(frame(22,24'hfedc31,1,128,128),32'hd9,1);
            report1(frame(0,0,8,128,128),0,0);
        join
        bank(1);
        fork
            report0(frame(22,1,2,128,128),32'h11,1);
            report1(frame(22,2,6,128,128),32'h22,1);
        join
        bank(3);

        // Explicit user choice activates MD emulation. The current two simple
        // reports happen to retain the same expected B/C and direction bits.
        emulated_type_0=1;emulated_type_1=2;ticks(10);bank(3);
        fork
            report0(frame(20,24'h0000ad,1,128,128),32'h00006c29,1);
            report1(frame(21,24'h000052,5,128,128),32'h00018096,1);
        join
        bank(3);
        check(joy_0[11] && !joy_0[6],"MD3 Start reaches pad without asserting console Pause/NMI");
        fork
            // ID22 is SMS, hence generic MD mapping: bit1 is C, not B.
            // Full-byte HAT16/255 are neutral even with extreme X/Y values.
            report0(frame(22,2,16,0,0),32'h20,1);
            report1(frame(54,24'h000080,255,255,255),32'h400,1);
        join
        bank(3);
        fork
            // A mixed old/new identity and buttons would produce neither
            // old0=0x20 nor next0=0x2000, and the continuous monitor catches it.
            report0(frame(20,4,8,128,128),32'h2000,1);
            report1(frame(54,2,8,128,128),32'h20,1);
        join
        bank(3);
        fork
            report0(frame(0,24'hffffff,0,0,0),0,0);
            report1(frame(22,24'h000031,2,128,128),32'h00010891,1);
        join
        bank(2);
        check(joy_1[11] && !joy_1[6],"P2-only MD6 Start remains distinct from console Pause/NMI");

        // Re-select SMS while the same physical controller remains attached.
        monitor=0;emulated_type_0=0;emulated_type_1=0;old1=32'hd1;
        ticks(10);bank(2);monitor=1;
        usb_joy_0=32'hf1234567;usb_joy_1=32'h81234567;
        usb_joy_2=32'h40123456;usb_joy_3=32'h20000001;
        ticks(10);bank(2);
        fork
            report0(frame(22,1,8,128,128),32'h10,1);
            report1(frame(22,2,8,128,128),32'h20,1);
        join
        bank(3);

        // An incomplete changed identity must not reinterpret a held button.
        stop1();
        peer1.prepare_status();peer1.status_bytes(frame(20,24'hffffff,0,0,0),2);
        ticks(100);bank(3);
        ticks(60000);
        check(!connected[1],"truncated P2 report times out and releases held inputs");
        old1=0;bank(1);
        fork
            report0(frame(22,0,255,0,255),0,1);
            report1(frame(54,1,7,128,128),32'h1a,1);
        join
        bank(3);
        check(joy_0===0,"valid neutral report owns the port without leaking USB buttons");

        stop_both();ticks(900000);bank(0);
        check(!osd,"disconnect timeout cannot retain OSD chord");
        old0=0;old1=0;
        fork
            report0(frame(0,0,8,128,128),0,0);
            report1(frame(21,24'h000031,1,128,128),32'hd9,1);
        join
        bank(2);

        allow_osd=1;
        fork
            report0(frame(22,24'h000021,4,128,128),32'h54,1);
            report1(frame(27,0,8,128,128),0,1);
        join
        bank(3);check(osd,"valid Down+Start+Button1 opens OSD");
        stop_both();osd_open=1;ticks(8);bank(0);
        check(user_out===7'h7f && !osd,"OSD releases serial pins, clears chord and lights OSD signal");
        allow_osd=0;old0=0;old1=0;
        osd_open=0;ticks(60);bank(0);
        fork
            report0(frame(22,24'h000031,1,128,128),32'hd9,1);
            report1(frame(22,2,2,128,128),32'h21,1);
        join
        bank(3);
        stop_both();reset=1;ticks(8);bank(0);pins_released();
        old0=0;old1=0;reset=0;ticks(60);bank(0);
        fork
            report0(frame(22,1,8,128,128),32'h10,1);
            report1(frame(22,2,8,128,128),32'h20,1);
        join
        bank(3);
        stop_both();selected=0;ticks(8);bank(0);pins_released();
        old0=0;old1=0;selected=1;ticks(60);bank(0);
        fork
            report0(frame(22,0,16,0,0),0,1);
            report1(frame(22,0,255,255,255),0,1);
        join
        bank(3);
        check(emulated_type_0===0 && emulated_type_1===0,"physical types did not change explicit SMS profile");
        check(connection_states_seen===4'b1111 && requested_reports==26 && completed_reports>=requested_reports && atomic_checks>10000,
              "non-vacuous coverage of every player allocation and repeated coherent wire transfers");
        $display("PASS SMS serial: half=%0dps, %0d requested fixture changes, %0d complete reports, %0d assertions, %0d atomic core-clock checks; SMS/MD/IDs20-21-22-54/neutral-HAT/USB4/P2alone/truncation/timeout/reconnect/OSD/reset/disable",
                 CORE_HALF_PS,requested_reports,completed_reports,checks,atomic_checks);
        $finish;
    end
    initial begin #300000000000;$fatal(1,"SMS serial fixture timeout");end
endmodule
