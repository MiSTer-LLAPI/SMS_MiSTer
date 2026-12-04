#!/usr/bin/env python3
"""Functional SMS LLAPI 1.2 tests. No Quartus, physical CDC or hardware acceptance."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

UPSTREAM = "bb77fbd8deca57e384d276e0ddb0454ee0242d32"
DRIVER_SHA256 = "e25b23648bab350b452ddf95bc0c02bc0d53407a7751d3ca95de125f6c5de88a"
ADAPTER_SHA256 = "c049811ae75104598d4872e109aef84447cbd41024aec600795968194fb48e75"
UNCHANGED_TESTS = {
    "llapi_test_peer.sv": "dd01fb3c54b78aad27de09fd83f7cfb5fc7376b4eb82b10fd5522eb0b5ce6b77",
    "tb_llapi12_port.sv": "38e551c7ba626255b8b1b6797834e6a1ba77f9195f83fc6b1127515854692eb3",
    "tb_snapshot_cdc.sv": "f547391f5883f95b42caaf0000e8dbe13985e61d07c87cc2c96feba890656400",
}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--iverilog", default=os.environ.get("IVERILOG", "iverilog"))
    parser.add_argument("--native-only", action="store_true",
                        help="Only peripheral-routing extraction/simulation and source guards; not full functional acceptance")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    output = (args.output or Path(tempfile.mkdtemp(prefix="sms-llapi12-"))).resolve()
    output.mkdir(parents=True, exist_ok=True)
    compiler = shutil.which(args.iverilog)
    if not compiler:
        raise SystemExit("iverilog not found; supply --iverilog or IVERILOG")
    vvp = Path(compiler).with_name("vvp")
    if not vvp.is_file():
        raise SystemExit("vvp must be available next to the selected iverilog")

    rtl = ["llapi/rtl/llapi_protocol.sv", "llapi/rtl/llapi_controller_port.sv",
           "llapi/rtl/llapi_snapshot_cdc.sv", "llapi/rtl/sms_llapi_decode.sv",
           "llapi/rtl/sms_llapi_bridge.sv"]
    tracked = [*rtl, "SMS.sv", "files.qip", "llapi/constraints.sdc"]
    tracked += [str(path.relative_to(root)) for path in sorted((root / "llapi/tests").iterdir())
                if path.is_file() and path.suffix in (".sv", ".py", ".tcl")]
    source_hashes = {path: sha256(root / path) for path in tracked}
    results = []

    def command(name, argv, timeout=180):
        try:
            result = subprocess.run(argv, cwd=root, text=True, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired as error:
            (output / (name + ".log")).write_text("TIMEOUT: " + str(error) + "\n")
            raise RuntimeError(name + " timed out") from error
        log = result.stdout + result.stderr
        (output / (name + ".log")).write_text(log)
        if result.returncode:
            raise RuntimeError(f"{name} exited {result.returncode}: {log[-3000:]}")
        return log.strip()

    cases = [("sms_decode", "tb_sms_decode", [])]
    cases += [("sms_native_routes", "tb_sms_native_routes", [])]
    cases += [(f"mailbox_20_half{half}", "tb_snapshot_cdc",
               ["-Ptb_snapshot_cdc.WIDTH=20", f"-Ptb_snapshot_cdc.DEST_HALF={half}"])
              for half in (7, 31)]
    cases += [(f"llapi12_port_ack{ack}", "tb_llapi12_port",
               [f"-Ptb_llapi12_port.EXTENDED_ACK={ack}"]) for ack in (0, 1)]
    cases += [(f"sms_serial_half{half}", "tb_sms_serial_bridge",
               [f"-Ptb_sms_serial_bridge.CORE_HALF_PS={half}"]) for half in (9311, 31001)]
    if args.native_only:
        cases = [case for case in cases if case[0] == "sms_native_routes"]

    def simulation(case):
        name, top, parameters = case
        executable = output / (name + ".vvp")
        sources = rtl + [f"llapi/tests/{top}.sv"]
        if top in ("tb_llapi12_port", "tb_sms_serial_bridge"):
            sources.append("llapi/tests/llapi_test_peer.sv")
        try:
            if top == "tb_sms_native_routes":
                generated = output / "sms_native_routes_from_top.sv"
                command(name + "_extract", [sys.executable, "llapi/tests/extract_native_routes.py",
                                           "SMS.sv", str(generated)], timeout=30)
                sources.append(str(generated))
            command(name + "_compile", [compiler, "-g2012", "-s", top, *parameters,
                                       "-o", str(executable), *sources], timeout=60)
            log = command(name, [str(vvp), str(executable)])
            passed = [line for line in log.splitlines() if line.startswith("PASS ")]
            if not passed:
                raise RuntimeError("no non-vacuous PASS checkpoint")
            return {"case": name, "passed": True, "result": passed[0]}
        except Exception as error:
            return {"case": name, "passed": False, "error": str(error)}

    with ThreadPoolExecutor(max_workers=2) as executor:
        for future in as_completed([executor.submit(simulation, case) for case in cases]):
            result = future.result()
            results.append(result)
            print(result.get("result", "FAIL " + result["case"] + ": " + result.get("error", "")), flush=True)

    if not args.native_only:
        try:
            log = command("cdc_inventory", ["tclsh", "llapi/tests/test_cdc_constraints.tcl",
                                            "llapi/constraints.sdc", "files.qip"], 30)
            if not log.startswith("PASS "):
                raise AssertionError("CDC inventory did not reach PASS")
            results.append({"case": "cdc_inventory", "passed": True, "result": log})
            print(log, flush=True)
        except Exception as error:
            results.append({"case": "cdc_inventory", "passed": False, "error": str(error)})

    try:
        assert source_hashes[rtl[0]] == DRIVER_SHA256, "Canonical Enhanced 1.2 engine changed"
        assert source_hashes[rtl[1]] == ADAPTER_SHA256, "Raw report adapter changed"
        for name, wanted in UNCHANGED_TESTS.items():
            assert source_hashes["llapi/tests/" + name] == wanted, "Changed inherited wire/mailbox fixture: " + name
        qip = (root / "files.qip").read_text()
        assert all(path in qip for path in rtl), "Production sources missing from QIP"
        assert "SYSTEMVERILOG_FILE rtl/llapi.sv" not in qip, "Legacy driver still selected"
        assert "SDC_FILE llapi/constraints.sdc" in qip, "CDC constraints not selected"
        top = (root / "SMS.sv").read_text()
        assert "USERIO,Off,SNAC,Gear2Gear,LLAPI 1.2;" in top, "Existing USERIO configuration indices changed"
        code = re.sub(r"/\*.*?\*/|//[^\n]*", "", top, flags=re.S)
        assignments = re.findall(r"\bUSER_OUT\s*(?:\[[^\]]+\])?\s*(?:<=|=(?!=))", code)
        assert len(assignments) == 1, "USER_IO has multiple procedural/continuous drivers"
        compact = re.sub(r"\s+", "", code)
        assert "assignUSER_OUT=userio_llapi?llapi_user_out:native_user_out;" in compact, "Exclusive native/LLAPI pin mux missing"
        assert "userio_snac=userio_mode==2'd1;" in compact and "gg_link=(userio_mode==2'd2)&gg;" in compact
        assert {path: sha256(root / path) for path in tracked} == source_hashes, "Sources changed during validation"
        results.append({"case": "unchanged_contracts_and_pin_mux", "passed": True,
                        "result": "PASS canonical engine/adapter/peer bytes, QIP selection, preserved USERIO indices and single pin driver"})
    except Exception as error:
        results.append({"case": "unchanged_contracts_and_pin_mux", "passed": False, "error": str(error)})

    accepted = bool(results) and all(result["passed"] for result in results)
    summary = {"accepted_for_functional_review": accepted and not args.native_only,
               "scope": "native_peripheral_routing_only" if args.native_only else "full_functional",
               "selected_scope_passed": accepted,
               "checked_at": datetime.now(timezone.utc).isoformat(),
               "upstream_reference": UPSTREAM, "driver_version": "1.2",
               "driver_sha256": source_hashes[rtl[0]], "tests": sorted(results, key=lambda row: row["case"]),
               "quartus_compiled": False, "timing_accepted": False,
               "physical_cdc_verified": False, "hardware_tested": False,
               "sources_sha256": source_hashes, "compiler": compiler, "runtime": str(vvp)}
    (output / "VALIDATION.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"{'PASS' if accepted else 'FAIL'} {len(results)} {summary['scope']} suites/guards; reports: {output}")
    return 0 if accepted else 1


if __name__ == "__main__":
    sys.exit(main())
