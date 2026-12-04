# SMS LLAPI 1.2 RTL

`llapi_protocol.sv` and `llapi_controller_port.sv` are the unmodified reviewed
LLAPI 1.2 engine and report adapter. Their exact SHA-256 values are recorded
in `../UPSTREAM.json` and checked by the functional and build workflows.

`sms_llapi_bridge.sv` owns the two serial ports and transfers coherent reports
through `llapi_snapshot_cdc.sv`. `sms_llapi_decode.sv` maps those reports to
the SMS and manually selected MD3/MD6 input formats. Native SNAC/Gear2Gear
pin routing remains in the upstream top level.

See `../README.md` for controls, provenance and acceptance limits. Synthetic
tests do not establish physical cable or controller compatibility.
