# SMS / Game Gear — LLAPI 1.2 upstream refresh

This development branch integrates the current MiSTer-devel SMS sources with
the LLAPI 1.2 transport. It is not a hardware-validated release. Build, timing
and physical CDC results must be taken from this branch's own reports.

## Source provenance

- Official upstream: [bb77fbd8deca57e384d276e0ddb0454ee0242d32](https://github.com/MiSTer-devel/SMS_MiSTer/tree/bb77fbd8deca57e384d276e0ddb0454ee0242d32),
  checked on 4 December 2026. Includes the 18 November 2026 Ys physical-SRAM
  savestate fix and earlier FM/PSG savestates, mapper, BIOS, Game Gear link,
  SC-3000/SK-1100 and Mega Drive pad-emulation updates.
- Original LLAPI integration: [de92ad2b4a40391d41eacb5e0ce681fa9ef27e47](https://github.com/MiSTer-LLAPI/SMS_MiSTer/tree/de92ad2b4a40391d41eacb5e0ce681fa9ef27e47).
- Unmodified LLAPI 1.2 engine: `llapi/rtl/llapi_protocol.sv`, SHA-256
  `e25b23648bab350b452ddf95bc0c02bc0d53407a7751d3ca95de125f6c5de88a`.
- Unmodified controller-report adapter: `llapi/rtl/llapi_controller_port.sv`,
  SHA-256 `c049811ae75104598d4872e109aef84447cbd41024aec600795968194fb48e75`.
- The unused legacy `rtl/llapi.sv` and generated legacy assignment defaults
  are removed from this branch. Their exact originals remain in the parent
  history. Native emulation RTL and the `sys/` framework come from upstream;
  only `SMS.sv` and `files.qip` connect the additional LLAPI modules.

The upstream commit must be checked again before each build. New commits are
integrated and tested as a source change, never substituted into an existing
build receipt.

## Selecting the port

Choose **Input → USERIO → LLAPI 1.2**. Existing stored values are preserved:

| Value | Port owner |
|---:|---|
| 0 | Off — ordinary USB input |
| 1 | Native upstream SNAC |
| 2 | Native upstream Gear2Gear |
| 3 | LLAPI 1.2, two controller ports |

Only the selected mode drives the physical User I/O pins. P1 uses pins 0/1,
P2 uses 4/5, pin 2 carries the OSD indication, and unused LLAPI pins 3/6 are
released. Gear2Gear and SNAC retain their upstream routing. Cable availability
and actual adapter/firmware compatibility must be verified before hardware
testing; these source-level routes are not a physical compatibility result.

## Controller mapping and USB ordering

SMS mode preserves the original two-button map: raw button 0 → Fire 1,
button 1 → Fire 2, button 5 → Pause/Start and button 4 → System E coin. Both
ports now use the same eight-bit pad width; the original first-port declaration
truncated the coin bit. Directions use the full, validated HAT byte. Neither
the legacy SMS state machine nor this adapter queries modes, so this migration
does not infer an analog-to-Dpad policy from an unqueried modes byte.

The user's **P1/P2 Controller: SMS 2B / MD 3B / MD 6B** selection stays manual.
In MD3/MD6 mode, physical Start feeds the Mega Drive TH protocol only; it does
not also assert the SMS console Pause/NMI. In SMS mode it retains Pause/GG
Start. The upstream USB mapping continues to expose Pause and Mega Drive
Start as separate inputs.
MD mappings follow the [original MegaDrive LLAPI integration](https://github.com/MiSTer-LLAPI/MegaDrive_MiSTer/blob/9d00b8c6f5116e2425d65d2a3d06296270055f90/MegaDrive.sv).
The [Bliss-Box controller specification](https://docs.google.com/document/d/12XpxrmKYx_jgfEPyw-O2zex1kTQZZ-NSBdLO2RQPRzM/edit)
identifies Genesis 3-button as **20**, Genesis 6-button as **21**, and SMS as
**22**; some examples in the 2019 driver header are outdated.

| Connected LLAPI ports | Input 1 | Input 2 | Input 3 | Input 4 |
|---|---|---|---|---|
| Neither | USB 1 | USB 2 | USB 3 | USB 4 |
| P1 only | LLAPI P1 | USB 1 | USB 2 | USB 3 |
| P2 only | USB 1 | LLAPI P2 | USB 2 | USB 3 |
| Both | LLAPI P1 | LLAPI P2 | USB 1 | USB 2 |

Upstream **Swap Joysticks** operates after this routing. Emulated pad types
remain attached to console ports. Down + Start + raw button 0 opens the OSD
from either valid LLAPI port. Reset/save-state shortcuts are not assigned to
previously unused LLAPI buttons; those upstream functions remain available
through the keyboard, OSD and normal USB mapping. USB buttons act through
their allocated player slots; when both LLAPI ports are connected, USB 1/2
occupy slots 3/4 and do not supply extra Pause/reset/save-state buttons to
the LLAPI players.

USB analog peripherals retain their existing analog sources. **Gun Control:
Joy1/Joy2** takes both aim and trigger from the selected physical USB joystick;
**Gun Port** chooses its console port, while the other pad retains its existing
route. With **USERIO: LLAPI 1.2** and **Paddle Control** enabled, each paddle's
Fire 1 comes from the same USB 1/2 index as its axis. **Swap Joysticks** exchanges
digital pads but does not exchange these fixed paddle axis/Fire 1 sources in
LLAPI mode. Off, SNAC and Gear2Gear retain their upstream paddle routing.
The LLAPI adapter implements digital pads; analog accessories continue to
use the native USB/SNAC paths.

## Clock domains and release behavior

Each serial engine runs at the actual 50 MHz clock. A coherent handshake
mailbox carries the 20 input bits used by the pad mapper into `clk_sys`.
Validity loss is delivered before a subsequent reconnect. OSD, port-mode
changes, system reset and loss of PLL lock clear both sides; reset release is
synchronized separately in each clock domain. The VBlank level is also
synchronized before reaching the transport.

The adapter disables automatic mode writes and the command interface.
This does not add rumble, Controller Guide or autofire. Protocol type 0 and
error types do not claim a player slot; older firmware that reported a real
Atari pad as type 0 requires separate investigation, not a silent bypass of
the driver's validation.

`constraints.sdc` places explicit bounds on the retained mailbox data and
handshake nets. These bounds do not prove full physical CDC closure. The
upstream clock groups and timing constraints are preserved. Physical CDC and
hardware acceptance remain pending even if nominal/multicorner timing passes.

## Verification

`python3 llapi/tests/run_tests.py --output llapi-reports/functional` exercises
the decoder, actual serial engine and integrated two-port bridge. The build
workflow retains compiler settings, logs, synthesis maps, original STA reports,
multicorner results, checksums and any newly produced experimental RBF.

A produced RBF is not a timing pass. Failed or incomplete checks remain failed
in the receipts. No stable acceptance or physical motor/controller validation
is inferred from compilation.
