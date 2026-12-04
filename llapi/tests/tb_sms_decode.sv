// SPDX-License-Identifier: GPL-2.0-or-later
// Independent physical-button truth tables from the original SMS/MegaDrive
// LLAPI mappings. Tests do not call production mapping functions.
`timescale 1ns/1ps
module tb_sms_decode;
    reg [7:0] controller_type=22, buttons=0;
    reg [3:0] hat_directions=0;
    reg [1:0] emulated_type=0;
    wire [31:0] joy;
    wire osd;
    sms_llapi_decode dut(.*);
    integer checks=0;
    integer ids[0:12];
    reg [31:0] expected;

    // Column = physical button bit. Value = all intended upstream joy bits.
    // SMS: b0 -> Button1, b1 -> Button2, b4 -> Select/Coin, b5 -> Start/Pause.
    function automatic [31:0] sms_column(input integer bit_number);
        case(bit_number)
            0:sms_column=32'h00000010;
            1:sms_column=32'h00000020;
            4:sms_column=32'h00000080;
            5:sms_column=32'h00000040;
            default:sms_column=0;
        endcase
    endfunction
    function automatic [31:0] md_column(input integer family,input integer bit_number);
        // Upstream exposes MD Start separately from the console Pause/NMI.
        // Mode retains the unused SMS Select bit; System E uses SMS mode.
        if(bit_number==4) md_column=32'h00010080;
        else if(bit_number==5) md_column=32'h00000800;
        else case(family)
            0:case(bit_number) // native MD3/MD6, Saturn and Jaguar layout
                0:md_column=32'h00000400; // A
                1:md_column=32'h00000010; // B
                2:md_column=32'h00002000; // X
                3:md_column=32'h00004000; // Y
                6:md_column=32'h00008000; // Z
                7:md_column=32'h00000020; // C
                default:md_column=0;
            endcase
            1:case(bit_number) // ID54 layout
                0:md_column=32'h00000010; // B
                1:md_column=32'h00000020; // C
                2:md_column=32'h00004000; // Y
                3:md_column=32'h00008000; // Z
                6:md_column=32'h00002000; // X
                7:md_column=32'h00000400; // A
                default:md_column=0;
            endcase
            default:case(bit_number) // generic, including SMS ID22
                0:md_column=32'h00000010; // B
                1:md_column=32'h00000020; // C
                2:md_column=32'h00000400; // A
                3:md_column=32'h00004000; // Y
                6:md_column=32'h00002000; // X
                7:md_column=32'h00008000; // Z
                default:md_column=0;
            endcase
        endcase
    endfunction
    function automatic integer family(input integer id);
        case(id)
            20,21,3,8,11:family=0;
            54:family=1;
            default:family=2;
        endcase
    endfunction
    task automatic check(input logic condition,input string description);
        checks=checks+1;
        if(condition!==1'b1)
            $fatal(1,"decode: %s id=%0d mode=%0d buttons=%h hat=%b got=%h expected=%h",
                   description,controller_type,emulated_type,buttons,hat_directions,joy,expected);
    endtask

    initial begin
        ids[0]=20;ids[1]=21;ids[2]=22;ids[3]=3;ids[4]=8;ids[5]=11;
        ids[6]=54;ids[7]=27;ids[8]=47;ids[9]=18;ids[10]=0;ids[11]=254;ids[12]=255;
        for(integer id_index=0;id_index<13;id_index=id_index+1) begin
            controller_type=ids[id_index];
            for(integer mode=0;mode<4;mode=mode+1) begin
                emulated_type=mode;
                for(integer value=0;value<256;value=value+1) begin
                    buttons=value;
                    for(integer directions=0;directions<16;directions=directions+1) begin
                        hat_directions=directions;
                        expected=directions;
                        for(integer bit_index=0;bit_index<8;bit_index=bit_index+1)
                            if(value & (1<<bit_index))
                                expected=expected | ((mode==1 || mode==2) ?
                                    md_column(family(ids[id_index]),bit_index) : sms_column(bit_index));
                        #1;
                        check(joy===expected,"physical-button truth table and all four direction bits");
                        check(osd===(hat_directions[2] && buttons[5] && buttons[0]),"historical OSD chord");
                        check((joy & 32'hfffe1300)===0,"no reset/save-state/other hidden shortcut");
                    end
                end
            end
        end
        // A connected identity never changes the user's emulated controller choice.
        emulated_type=0;buttons=8'hff;hat_directions=0;
        for(integer id_index=0;id_index<13;id_index=id_index+1)begin
            controller_type=ids[id_index];#1;expected=32'hf0;
            check(joy===expected,"all physical identities retain two-button SMS emulation when selected");
        end
        // Hold the same physical Start button while the user changes mode.
        // It must never assert the SMS Pause/NMI together with MD Start.
        controller_type=20;buttons=8'h20;hat_directions=0;
        for(integer mode=0;mode<4;mode=mode+1)begin
            emulated_type=mode;
            expected=(mode==1 || mode==2) ? 32'h800 : 32'h40;
            #1;check(joy===expected,"explicit SMS/MD modes keep Pause and MD Start distinct");
        end
        $display("PASS SMS decode: %0d assertions; 13 IDs/all256button-combinations/all16directions/4explicit-modes/OSD/no-hidden-shortcuts/MD-Start-without-Pause",checks);
        $finish;
    end
    initial begin #2000000;$fatal(1,"SMS decode timeout");end
endmodule
