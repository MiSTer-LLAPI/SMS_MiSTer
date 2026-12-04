# SMS LLAPI 1.2 functional tests

Run from the repository root:

```sh
python3 llapi/tests/run_tests.py --iverilog /path/to/iverilog --output /path/to/reports
```

`vvp` must be beside the selected `iverilog`. The runner also needs Python 3
and `tclsh`. It saves per-case compiler/runtime logs and `VALIDATION.json`;
any failed suite or contract check returns a nonzero exit code. The receipt
pins the exact source bytes used and rejects source changes during the run.

## Coverage

- **Decoder:** an independent physical-button truth table checks all 256
  button combinations, all 16 direction combinations and all four explicit
  emulated controller settings across 13 physical IDs. IDs 20/21 use the
  original MD layout; ID 22 is SMS and uses the generic layout in MD mode;
  ID 54 has its own layout. Tests cover SMS Button 1/2, Pause/Start,
  Select/Coin, MD A/B/C/X/Y/Z/Start/Mode, the OSD chord and the absence of
  implicit reset/save-state shortcuts. MD3/MD6 Start must assert the upstream
  MD Start bit without also asserting the independent SMS Pause/NMI bit;
  SMS and fallback modes retain Pause on the same physical button. A held
  Start is checked across every explicit mode change. The upstream MD pad emulator decides
  which extended buttons are exposed in MD3 versus MD6 mode.
- **Real wire transport:** the unchanged production LLAPI 1.2 engine and
  controller adapter communicate with a synthetic open-drain peer through
  their serial pins. The inherited transport tests run with both ACK policies
  and cover complete/partial reports, invalid whole-byte HATs, noise, error
  replies, receive/poll timeouts, disable and reconnect.
- **Actual SMS bridge:** two independently responding peers drive the real
  serial engines, adapter and 20-bit CDC mailbox. Twenty-six requested report
  changes exercise every allocation of two LLAPI devices among four USB
  slots, including P2 alone. A continuous monitor rejects mixed old/new
  identity/button/HAT outputs at every core clock edge. Both an asynchronous
  faster and slower core clock are tested. Neutral HATs with extreme unused
  analog fields must remain neutral. Real serial reports exercise distinct
  MD Start and Pause outputs in MD3 and P2-only MD6. Partial reports, disconnect, reconnect,
  OSD, reset and deselection must release held inputs and cannot replay a
  previous report.
- **Native peripherals:** a short fixture extracts the actual lightgun
  axis/button expressions and paddle overlay from `SMS.sv`. Its 1,024 cases
  cover every USERIO mode, LLAPI allocation, Swap setting, paddle enable,
  gun source and pair of USB trigger bits. Gun aim/trigger must use the same
  physical USB source; LLAPI-mode paddle Fire 1 must use its fixed USB axis
  index. Other paddle bits and Off/SNAC/Gear2Gear routing stay unchanged.
  A source guard also pins the unchanged upstream gun destination/other-pad
  block and checks the HPS USB axis/button connections.
- **Mailbox:** a stopped destination clock and a queued disconnect/reconnect
  exercise the release barrier and newest-sample coalescing at the actual
  20-bit payload width, with two clock ratios.
- **CDC constraint inventory:** Tcl stubs verify 46 unique physical net bounds
  and rejection of missing, duplicate or ambiguous register names and missing
   synchronizer stages. Router-created `~DUPLICATE` registers must fail even
   when their names do not directly match a selector. The production QIP is
   checked for preservation, anti-duplication and retiming settings scoped only
   to `llapi_snapshot_cdc`; changed settings or a broader scope are rejected.
- **Integration contracts:** byte identity of the production engine/adapter,
  QIP source/constraint selection, preserved USERIO indices 0/1/2 and one
  exclusive native/LLAPI pin driver are checked.

The peer, standalone transport test and mailbox test were copied unchanged
from the previously validated LLAPI 1.2 controller-profile integration. Their
expected hashes are checked by the runner. No test forces an internal
production register or bypasses a serial transaction.

## Scope of the result

Passing these checks means the RTL has passed this functional review. It does
**not** establish Quartus compilation, timing closure, physical CDC safety or
controller/adapter hardware compatibility. The Tcl inventory uses stubs and
does not substitute for inspection of the fitted paths and timing reports.
Those outcomes remain explicitly false in `VALIDATION.json`.

For a change confined to the native-peripheral routing, `--native-only` runs
that extracted fixture and the source guards without replaying the serial
transport suites. Its receipt explicitly uses scope
`native_peripheral_routing_only` and does not claim full functional acceptance.
The default invocation runs all suites, including the native routing fixture.
