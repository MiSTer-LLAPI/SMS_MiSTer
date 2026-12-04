#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build the SMS upstream refresh and retain original evidence, including rejected RBFs."""
from datetime import datetime, timezone
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time

from build_helpers.evidence import (
    constraints_evidence, fresh_file, sha256, synthesis_evidence, timing_evidence,
)
from build_helpers.latest_upstream import (
    LEGACY_SHA, UPSTREAM_REPOSITORY, UPSTREAM_SHA, latest_upstream_evidence,
)
from build_helpers.quartus_runner import (
    BUILD_IMAGE, QUARTUS_TOOLS, cleanup_container, container_command, version_evidence,
)

ROOT = Path(__file__).resolve().parents[1]
DRIVER_SHA256 = "e25b23648bab350b452ddf95bc0c02bc0d53407a7751d3ca95de125f6c5de88a"
ADAPTER_SHA256 = "c049811ae75104598d4872e109aef84447cbd41024aec600795968194fb48e75"
SETTINGS_SUFFIXES = {".qsf", ".qpf", ".qip", ".sdc", ".tcl", ".qdf"}
REPORT_SUFFIXES = {".rpt", ".summary", ".smsg", ".pin", ".done"}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def run_command(command, log, timeout):
    with log.open("w") as stream:
        stream.write("Command: " + " ".join(command) + "\n")
        stream.flush()
        process = subprocess.Popen(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        try:
            return process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            # Stop the compiler's child processes too before freezing reports.
            try:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                pass
            except ProcessLookupError:
                pass
            finally:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
            raise


def snapshot_settings(paths, target):
    inventory = {}
    for name in paths:
        path = ROOT / name
        if path.is_file() and path.suffix in SETTINGS_SUFFIXES:
            copy = target / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, copy)
            inventory[name] = sha256(copy)
    return inventory


def collect_reports(revision, output, started_ns, sta_only=False):
    inventory = {}
    for folder in (ROOT / "output_files", ROOT):
        for path in folder.glob(revision + (".sta.*" if sta_only else ".*")):
            if not path.is_file() or path.suffix not in REPORT_SUFFIXES:
                continue
            relative = path.relative_to(ROOT)
            target = output / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            # Existing evidence is immutable, including on an exception path.
            if not target.exists():
                shutil.copy2(path, target)
            inventory[str(relative)] = {
                "archived_as": str(target), "sha256": sha256(target),
                "fresh": fresh_file(target, started_ns), "bytes": target.stat().st_size,
            }
    return inventory


def preflight(revision):
    if revision != "SMS" or not all((ROOT / (revision + suffix)).is_file() for suffix in (".qsf", ".qpf")):
        raise RuntimeError("This wrapper builds the SMS project revision only")
    if git("status", "--porcelain", "--untracked-files=no"):
        raise RuntimeError("Build from a clean committed source tree")
    if os.environ.get("GITHUB_SHA") and git("rev-parse", "HEAD") != os.environ["GITHUB_SHA"]:
        raise RuntimeError("Checked-out source differs from the workflow trigger SHA")
    if os.environ.get("BUILD_IMAGE") and os.environ["BUILD_IMAGE"] != BUILD_IMAGE:
        raise RuntimeError("The reported build image differs from the pinned workflow image")
    for label, commit in (("upstream", UPSTREAM_SHA), ("legacy LLAPI", LEGACY_SHA)):
        if subprocess.run(["git", "merge-base", "--is-ancestor", commit, "HEAD"], cwd=ROOT).returncode:
            raise RuntimeError(f"The pinned {label} base is not an ancestor of this checkout")
    for name, expected in (("llapi/rtl/llapi_protocol.sv", DRIVER_SHA256),
                           ("llapi/rtl/llapi_controller_port.sv", ADAPTER_SHA256)):
        if sha256(ROOT / name) != expected:
            raise RuntimeError(f"Unexpected source hash: {name}")
    qip = (ROOT / "files.qip").read_text()
    active = "\n".join(line for line in qip.splitlines() if not line.lstrip().startswith("#"))
    required = ("llapi/rtl/llapi_protocol.sv", "llapi/rtl/llapi_controller_port.sv", "llapi/constraints.sdc")
    if not all(name in active for name in required) or re.search(r"SYSTEMVERILOG_FILE\s+rtl/llapi\.sv", active):
        raise RuntimeError("SMS sources do not select the reviewed LLAPI transport and constraints")
    qsf = (ROOT / "SMS.qsf").read_text()
    for setting, value in (("MIN_CORE_JUNCTION_TEMP", "-40"), ("MAX_CORE_JUNCTION_TEMP", "100")):
        if not re.search(r"^\s*set_global_assignment\s+-name\s+" + setting + r'\s+"?' + value + r'"?\s*$', qsf, re.M):
            raise RuntimeError("Operating-temperature settings differ from the audited SMS corner contract")
    # Keep upstream timing exceptions visible and unchanged; scoped LLAPI net
    # bounds are additional constraints, not replacements for the platform SDC.
    upstream_sdc = subprocess.check_output(["git", "show", UPSTREAM_SHA + ":sys/sys_top.sdc"], cwd=ROOT)
    if (ROOT / "sys/sys_top.sdc").read_bytes() != upstream_sdc:
        raise RuntimeError("The upstream platform SDC was modified")
    for directory in ("output_files", "db", "incremental_db"):
        path = ROOT / directory
        if path.exists() and any(path.iterdir()):
            raise RuntimeError(f"Use a fresh build checkout; {directory} already contains generated data")
    return [name for name in subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0") if name]


def build_candidate(revision, output):
    output = output.resolve()
    if output.exists() and any(output.iterdir()):
        raise RuntimeError("Use a new empty evidence directory; previous evidence will not be overwritten")
    output.mkdir(parents=True, exist_ok=True)
    started_ns = time.time_ns()
    info = {
        "schema_version": 1, "revision": revision, "source_repository": "MiSTer-LLAPI/SMS_MiSTer",
        "upstream_repository": UPSTREAM_REPOSITORY, "upstream_commit": UPSTREAM_SHA,
        "legacy_llapi_commit": LEGACY_SHA, "driver_version": "1.2",
        "driver_sha256": DRIVER_SHA256, "adapter_sha256": ADAPTER_SHA256,
        "driver_verified": False, "latest_upstream_passed": False,
        "build_image": BUILD_IMAGE, "expected_build_image": BUILD_IMAGE,
        "reported_build_image": os.environ.get("BUILD_IMAGE"),
        "compiler_version_passed": False,
        "run_id": os.environ.get("GITHUB_RUN_ID"), "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "trigger_sha": os.environ.get("GITHUB_SHA"), "started_at": datetime.now(timezone.utc).isoformat(),
        "compile_success": False, "multicorner_sta_success": False, "rbf_generated": False,
        "five_category_timing_passed": False, "multicorner_timing_passed": False,
        "constraints_passed": False, "synthesis_driver_verified": False,
        "compile_and_timing_passed": False, "candidate_accepted": False, "stable_accepted": False,
        "physical_cdc_passed": False, "physical_cdc_status": "pending_full_path_all_corner_analysis",
        "hardware_validation": "pending", "publication": "not_performed",
        "cdc_scoped_net_bounds": {"mailbox_data_bits": 20, "ports": 2, "expected_bounds": 46, "bound_ns": 8.0},
        "runtime_clock_modes_sta": "pending",
        "limitations": ["Net-delay bounds do not prove full-path, all-corner CDC acceptance.",
                        "Multicorner STA covers fitted clocks, not every runtime clock reconfiguration.",
                        "Synthetic controller tests do not establish physical adapter/controller compatibility."],
        "commands": [], "source_files_sha256": {}, "errors": [],
    }
    paths = []
    rbf = ROOT / "output_files" / (revision + ".rbf")
    compile_started = None
    multicorner_started = None

    def invoke(command, filename, timeout):
        actual = command
        container = None
        if command[0] in QUARTUS_TOOLS:
            actual, container = container_command(command, ROOT)
        record = {"command": actual, "requested_command": command,
                  "log": filename, "timeout_seconds": timeout}
        if container:
            record.update(container_name=container, build_image=BUILD_IMAGE)
        info["commands"].append(record)
        phase = Path(filename).stem
        print(f"[{datetime.now(timezone.utc).isoformat()}] {phase}: started", flush=True)
        try:
            record["returncode"] = run_command(actual, output / filename, timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            record["error"] = str(exc)
            record["returncode"] = None
            info["errors"].append(str(exc))
        finally:
            print(f"[{datetime.now(timezone.utc).isoformat()}] {phase}: finished; "
                  f"returncode={record.get('returncode')}", flush=True)
            if container:
                record["container_cleanup"] = cleanup_container(container)
                if not record["container_cleanup"]["accepted"]:
                    raise RuntimeError("Compiler container cleanup failed: " + container)
        return record["returncode"]

    try:
        paths = preflight(revision)
        info["driver_verified"] = True
        info["source_commit"] = git("rev-parse", "HEAD")
        info["source_tree"] = git("rev-parse", "HEAD^{tree}")
        info["source_files_sha256"] = {name: sha256(ROOT / name) for name in paths if (ROOT / name).is_file()}
        info["original_settings_sha256"] = snapshot_settings(paths, output / "original-settings")
        info["upstream_sdc_preserved"] = True
        info["preexisting_timing_exception_directives"] = [line.strip() for line in
            (ROOT / "sys/sys_top.sdc").read_text().splitlines() if re.match(
                r"\s*(set_false_path|set_clock_groups|set_multicycle_path)\b", line)]
        # Reject a stale checkout before downloading the compiler as well as
        # after the download; retain both independent observations.
        before_pull = latest_upstream_evidence(ROOT / "llapi/UPSTREAM.json")
        info["upstream_before_image_pull"] = before_pull
        save_json(output / "UPSTREAM-BEFORE-PULL.json", before_pull)
        if not before_pull["accepted"]:
            info["latest_upstream"] = before_pull
            save_json(output / "UPSTREAM-LATEST.json", before_pull)
            raise RuntimeError("Latest upstream verification failed: " + before_pull.get("error", "evidence rejected"))
        # Pull separately so a large image download cannot consume the short
        # version-probe timeout. Python and Git keep running on the current host.
        info["image_pull_returncode"] = invoke(["docker", "pull", BUILD_IMAGE], "docker-pull.log", 1800)
        if info["image_pull_returncode"] != 0:
            raise RuntimeError("Pinned Quartus image pull failed")
        # Repeat the workflow's early query after any container-image download,
        # immediately before Quartus. Local builds receive the same live gate.
        info["latest_upstream"] = latest_upstream_evidence(ROOT / "llapi/UPSTREAM.json")
        save_json(output / "UPSTREAM-LATEST.json", info["latest_upstream"])
        info["latest_upstream_passed"] = info["latest_upstream"]["accepted"]
        if not info["latest_upstream_passed"]:
            raise RuntimeError("Latest upstream verification failed: " + info["latest_upstream"].get("error", "evidence rejected"))
        info["version_returncode"] = invoke(["quartus_sh", "--version"], "quartus-version.log", 30)
        if info["version_returncode"] != 0:
            raise RuntimeError("Quartus version command failed")
        info["compiler_version"] = version_evidence((output / "quartus-version.log").read_text())
        info["compiler_version_passed"] = info["compiler_version"]["accepted"]
        save_json(output / "COMPILER-VERSION.json", info["compiler_version"])
        if not info["compiler_version_passed"]:
            raise RuntimeError("Quartus version does not match the reviewed native SMS compiler contract")
        compile_started = time.time_ns()
        info["compile_returncode"] = invoke(
            ["quartus_sh", "--flow", "compile", revision, "-c", revision], "compile.log", 7200)
        info["compile_success"] = info["compile_returncode"] == 0 and fresh_file(rbf, compile_started)
        info["compile_reports"] = collect_reports(revision, output / "compile-reports", compile_started)
        compile_sta = output / "compile-reports/output_files" / (revision + ".sta.rpt")
        native_timing = timing_evidence(compile_sta, compile_started)
        native_constraints = constraints_evidence(compile_sta, compile_started)
        synthesized = synthesis_evidence(output / "compile-reports/output_files" / (revision + ".map.rpt"), compile_started)
        save_json(output / "TIMING-native.json", native_timing)
        save_json(output / "CONSTRAINTS-native.json", native_constraints)
        save_json(output / "SYNTHESIS.json", synthesized)
        info["five_category_timing_passed"] = native_timing["accepted"]
        info["synthesis_driver_verified"] = synthesized["accepted"]
        # A flow can return failure for STA after a completed fit. Keep trying
        # the separate analysis when a fresh routed RBF proves the fit exists.
        if fresh_file(rbf, compile_started):
            multicorner_started = time.time_ns()
            info["multicorner_sta_returncode"] = invoke(
                ["quartus_sta", revision, "-c", revision, "--multicorner=on", "--do_report_timing"],
                "multicorner-sta.log", 1800)
            info["multicorner_reports"] = collect_reports(
                revision, output / "multicorner-reports", multicorner_started, sta_only=True)
        else:
            info["errors"].append("Multicorner STA skipped because no fresh RBF was produced")
        multicorner_sta = output / "multicorner-reports/output_files" / (revision + ".sta.rpt")
        multi_timing = timing_evidence(multicorner_sta, multicorner_started or started_ns, multicorner=True)
        multi_constraints = constraints_evidence(multicorner_sta, multicorner_started or started_ns)
        save_json(output / "TIMING-multicorner.json", multi_timing)
        save_json(output / "CONSTRAINTS-multicorner.json", multi_constraints)
        info["multicorner_sta_success"] = info.get("multicorner_sta_returncode") == 0 and fresh_file(multicorner_sta, multicorner_started or started_ns)
        info["multicorner_timing_passed"] = info["multicorner_sta_success"] and multi_timing["accepted"]
        info["constraints_passed"] = native_constraints["accepted"] and multi_constraints["accepted"]
        for label, evidence in (("native timing", native_timing), ("multicorner timing", multi_timing),
                                ("native constraints", native_constraints), ("multicorner constraints", multi_constraints),
                                ("synthesis", synthesized)):
            if not evidence["accepted"]:
                info["errors"].append(label + ": " + evidence.get("error", "evidence rejected"))
        save_json(output / "TIMING.json", {
            "accepted": info["five_category_timing_passed"] and info["multicorner_timing_passed"],
            "native": native_timing, "multicorner": multi_timing,
        })
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        info["errors"].append(str(exc))
    finally:
        if compile_started is not None and "compile_reports" not in info:
            info["compile_reports"] = collect_reports(revision, output / "compile-reports", compile_started)
        if paths:
            info["compiled_settings_sha256"] = snapshot_settings(paths, output / "compiled-settings")
            info["changed_tracked_sources"] = [name for name, digest in info["source_files_sha256"].items()
                if not (ROOT / name).is_file() or sha256(ROOT / name) != digest]
            if info["changed_tracked_sources"]:
                info["errors"].append("Tracked source files changed during the build")
        if compile_started is not None and fresh_file(rbf, compile_started):
            experimental = output / "experimental"
            experimental.mkdir(exist_ok=True)
            shutil.copy2(rbf, experimental / rbf.name)
            info["rbf_generated"] = True
            info["generated_rbf"] = {"name": rbf.name, "bytes": rbf.stat().st_size, "sha256": sha256(rbf),
                                      "archived_as": "experimental/" + rbf.name}
        generated_id = ROOT / "build_id.v"
        if compile_started is not None and fresh_file(generated_id, compile_started):
            target = output / "generated-inputs/build_id.v"
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(generated_id, target)
            info["generated_inputs_sha256"] = {"build_id.v": sha256(target)}
        info["compile_and_timing_passed"] = all(info[key] for key in (
            "latest_upstream_passed", "compiler_version_passed", "compile_success", "five_category_timing_passed", "multicorner_timing_passed",
            "constraints_passed", "synthesis_driver_verified")) and not info["errors"]
        info["finished_at"] = datetime.now(timezone.utc).isoformat()
        info["report_files_sha256"] = {str(path.relative_to(output)): sha256(path)
            for path in sorted(output.rglob("*")) if path.is_file() and path.name != "BUILD.json"}
        save_json(output / "BUILD.json", info)
        if (output / "experimental").is_dir():
            save_json(output / "experimental/BUILD.json", info)
    return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", choices=["SMS"], default="SMS")
    parser.add_argument("--output", type=Path, default=ROOT / "llapi-reports/build")
    args = parser.parse_args()
    try:
        info = build_candidate(args.revision, args.output)
    except (OSError, RuntimeError) as exc:
        print(str(exc), flush=True)
        return 1
    print(json.dumps({key: info[key] for key in (
        "revision", "latest_upstream_passed", "compile_success", "rbf_generated", "multicorner_timing_passed",
        "constraints_passed", "synthesis_driver_verified", "compile_and_timing_passed",
        "candidate_accepted", "hardware_validation", "errors")}), flush=True)
    return 0 if info["compile_and_timing_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
