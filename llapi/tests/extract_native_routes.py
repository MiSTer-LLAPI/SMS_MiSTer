#!/usr/bin/env python3
"""Extract the actual SMS peripheral routes for a small behavioral test."""
import hashlib
from pathlib import Path
import re
import sys

# Whitespace/comment-independent hash of the gun destination/other-pad block
# from MiSTer-devel bb77fbd8deca57e384d276e0ddb0454ee0242d32:SMS.sv.
UPSTREAM_GUN_ROUTE_SHA256 = "a4ca23b503fbfb99e5bff6339bd87d9402cda5209c56285b1f734758f508f22b"


def block(code, condition):
    matches = list(re.finditer(r"\bif\s*\(\s*" + condition + r"\s*\)\s*begin\b", code))
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one {condition} block")
    start = matches[0].start()
    depth = 0
    for token in re.finditer(r"\b(begin|end)\b", code[start:]):
        depth += 1 if token[1] == "begin" else -1
        if depth == 0:
            return code[start:start + token.end()]
    raise ValueError(f"Unterminated {condition} block")


def extract(top):
    code = re.sub(r"/\*.*?\*/|//[^\n]*", "", top, flags=re.S)
    compact = re.sub(r"\s+", "", code)
    for port in range(2):
        assert f".joystick_{port}(usb_joy_{port})" in compact, "USB button source changed"
        assert f".joystick_l_analog_{port}({{joy{port}_y,joy{port}_x}})" in compact, "USB axis source changed"
    gun_route = re.sub(r"\s+", "", block(code, "gun_en"))
    assert hashlib.sha256(gun_route.encode()).hexdigest() == UPSTREAM_GUN_ROUTE_SHA256, "Native gun destination/other-pad routing changed"
    matches = re.findall(r"\blightgun\s+lightgun\s*\((.*?)\n\s*\);", code, re.S)
    if len(matches) != 1:
        raise ValueError("Expected exactly one native lightgun instance")
    connections = {}
    for name in ("JOY_X", "JOY_Y", "JOY"):
        values = re.findall(r"\." + name + r"\s*\(([^()]*)\)", matches[0])
        if len(values) != 1:
            raise ValueError(f"Expected exactly one lightgun {name} connection")
        connections[name] = values[0]
    paddle = block(code, "paddle_en")
    return f"""// Generated from SMS.sv by extract_native_routes.py; do not edit.
`timescale 1ns/1ps
module sms_native_routes_from_top(
    input wire clk_sys, userio_llapi, paddle_en,
    input wire [1:0] gun_mode,
    input wire [31:0] usb_joy_0, usb_joy_1, joy_0, joy_1,
    input wire [7:0] joy0_x, joy0_y, joy1_x, joy1_y,
    input wire [7:0] before_a, before_b,
    input wire [3:0] paddle_0_nib, paddle_1_nib,
    input wire paddle_0_tr, paddle_1_tr,
    output wire [7:0] gun_x, gun_y, gun_buttons,
    output reg [7:0] joya, joyb
);
    assign gun_x = {connections['JOY_X']};
    assign gun_y = {connections['JOY_Y']};
    assign gun_buttons = {connections['JOY']};
    always @(posedge clk_sys) begin
        joya <= before_a;
        joyb <= before_b;
        {paddle}
    end
endmodule
"""


if __name__ == "__main__":
    Path(sys.argv[2]).write_text(extract(Path(sys.argv[1]).read_text()))
    print("PASS SMS native-route extraction: real lightgun connections/paddle overlay; unchanged upstream gun destination/other-pad routing")
