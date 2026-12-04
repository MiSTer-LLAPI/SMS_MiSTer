# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic negative evidence fixtures; these tests make no FPGA build claim."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_helpers.evidence import (EXPECTED_CORNERS, REQUIRED_NETLIST_FILES, TIMING_CATEGORIES,
                                   TIMING_FAILURE_MESSAGE, constraints_evidence,
                                   synthesis_evidence, timing_evidence)
import build_candidate as build


def timing_report(corners=True):
    text = "".join(f"Info (332146): Worst-case {category} slack is 0.100\n"
                   for category in sorted(TIMING_CATEGORIES))
    if corners:
        for corner in sorted(EXPECTED_CORNERS):
            for category in sorted(TIMING_CATEGORIES):
                text += (f"\n; {corner} {category.title()} Summary ;\n+------+\n"
                         "; Clock ; Slack ; End Point TNS ;\n+------+\n"
                         "; clock_fixture ; 0.100 ; 0.000 ;\n+------+\n\n")
    return text


def sdc_report():
    return ("\n; SDC File List ;\n+------+\n; SDC File Path ; Status ; Read at ;\n"
            "; sys/sys_top.sdc ; OK ; fixture ;\n; llapi/constraints.sdc ; OK ; fixture ;\n\n")


def map_report():
    text = "".join(f"; {name} ; yes ; User SystemVerilog HDL File ; /core/{name} ; work ;\n"
                   for name in sorted(REQUIRED_NETLIST_FILES))
    for port in (0, 1):
        text += (f"; |LLAPI_Enhanced:protocol| ; 100 (100) ; 80 (80) ; 0 ; 0 ; 0 ; 0 ; "
                 f"|sys_top|emu:emu|sms_llapi_bridge:llapi_bridge|llapi_controller_port:port[{port}].transport|LLAPI_Enhanced:protocol ; LLAPI_Enhanced ; work ;\n")
    return text


class RejectionGates(unittest.TestCase):
    def test_multicorner_must_be_complete_finite_and_nonnegative(self):
        good = timing_report()
        cases = [
            ("all_corners", good, True),
            ("zero_margin", good.replace("0.100", "0.000"), True),
            ("negative_global", good.replace("slack is 0.100", "slack is -0.001", 1), False),
            ("negative_corner", good.replace("; 0.100 ;", "; -0.001 ;", 1), False),
            ("negative_tns", good.replace("; 0.000 ;", "; -0.001 ;", 1), False),
            ("missing_corner", good.replace("Slow 1100mV 100C Model", "unexpected corner"), False),
            ("missing_category", good.replace("Removal Summary", "Other Summary"), False),
            ("nan", good.replace("; 0.100 ;", "; nan ;", 1), False),
            ("no_corner_report", timing_report(False), False),
        ]
        with tempfile.TemporaryDirectory() as temporary:
            report = Path(temporary) / "SMS.sta.rpt"
            for name, text, accepted in cases:
                with self.subTest(case=name):
                    report.write_text(text)
                    self.assertIs(timing_evidence(report, 0, True)["accepted"], accepted)
            os.utime(report, ns=(1, 1))
            self.assertFalse(timing_evidence(report, 2, True)["accepted"])

    def test_missing_ignored_or_failed_constraints_are_rejected(self):
        cases = [(sdc_report(), True),
                 (sdc_report().replace("llapi/constraints.sdc", "other.sdc"), False),
                 (sdc_report().replace("; OK ;", "; FAILED ;", 1), False),
                 (sdc_report() + "Warning (332174): Ignored constraint in llapi/constraints.sdc\n", False),
                 (sdc_report() + "Error: SMS LLAPI CDC: missing register\n", False),
                 (sdc_report() + "Critical Warning (332148): Different critical warning\n", False),
                 (sdc_report() + "Critical Warning (332149): Timing requirements not met\n", False),
                 (sdc_report() + "Error (332148): Timing requirements not met\n", False)]
        with tempfile.TemporaryDirectory() as temporary:
            report = Path(temporary) / "SMS.sta.rpt"
            for text, accepted in cases:
                report.write_text(text)
                self.assertIs(constraints_evidence(report, 0)["accepted"], accepted)

    def test_timing_warning_is_separate_from_constraint_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = Path(temporary) / "SMS.sta.rpt"
            for negative_slack in (False, True):
                with self.subTest(negative_slack=negative_slack):
                    timing = timing_report()
                    if negative_slack:
                        timing = timing.replace("; 0.100 ;", "; -0.146 ;", 1)
                    raw = timing + sdc_report() + TIMING_FAILURE_MESSAGE + "\n"
                    report.write_text(raw)
                    self.assertTrue(constraints_evidence(report, 0)["accepted"])
                    timed = timing_evidence(report, 0, True)
                    self.assertFalse(timed["accepted"])
                    self.assertEqual(timed["timing_failure_messages"], [TIMING_FAILURE_MESSAGE])
                    error = ("Error (332000): SMS LLAPI CDC: ambiguous selection for "
                             "port[0].mailbox|holding[20]\n")
                    report.write_text(raw + error)
                    rejected = constraints_evidence(report, 0)
                    self.assertFalse(rejected["accepted"])
                    self.assertIn(error.strip(), rejected["fatal_messages"])
                    self.assertNotIn(TIMING_FAILURE_MESSAGE, rejected["fatal_messages"])

    def test_synthesis_requires_used_sources_and_two_implemented_engines(self):
        good = map_report()
        cases = [(good, True),
                 (good.replace("llapi/rtl/llapi_protocol.sv ; yes", "llapi/rtl/llapi_protocol.sv ; no"), False),
                 (good.replace("port[1]", "port[0]"), False),
                 (good.replace("; 80 (80) ;", "; 0 (0) ;", 1), False),
                 (good + "; rtl/llapi.sv ; yes ; User SystemVerilog HDL File ; old ; work ;\n", False)]
        with tempfile.TemporaryDirectory() as temporary:
            report = Path(temporary) / "SMS.map.rpt"
            for text, accepted in cases:
                report.write_text(text)
                self.assertIs(synthesis_evidence(report, 0)["accepted"], accepted)

    def test_failed_build_keeps_fresh_rbf_and_original_flow_report(self):
        # A mocked compiler creates files in a temporary directory. This checks
        # retention/acceptance policy, not HDL functionality or physical timing.
        for returncode, negative_corner, native_missing, accepted in (
                (0, False, False, True), (7, False, False, False),
                (0, True, False, False), (0, False, True, False)):
            with self.subTest(returncode=returncode, negative_corner=negative_corner,
                              native_missing=native_missing), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary) / "source"
                root.mkdir()
                (root / "sys").mkdir()
                (root / "sys/sys_top.sdc").write_text("set_false_path -from fixture\n")
                (root / "SMS.qsf").write_text("# fixture\n")
                output = Path(temporary) / "evidence"
                native = timing_report(False) + sdc_report()
                multi = timing_report() + sdc_report()
                if negative_corner:
                    multi = multi.replace("; 0.100 ;", "; -0.001 ;", 1)

                def command(argv, log, timeout):
                    log.write_text("Synthetic command fixture\n")
                    if argv[:2] == ["docker", "pull"]:
                        return 0
                    # Preserve the report fixtures while exercising the actual
                    # Docker command construction used by the host wrapper.
                    tool = Path(argv[argv.index("--entrypoint") + 1]).name
                    if "--version" in argv:
                        log.write_text("Quartus Prime Shell\nVersion 17.0.2 Build 602 07/19/2017 SJ Lite Edition\n")
                        return 0
                    generated = root / "output_files"
                    generated.mkdir(exist_ok=True)
                    if tool == "quartus_sta":
                        (generated / "SMS.sta.rpt").write_text(multi)
                        return 0
                    if "compile" in argv:
                        (generated / "SMS.rbf").write_bytes(b"synthetic rejected-or-passing RBF fixture")
                        (generated / "SMS.map.rpt").write_text(map_report())
                        if not native_missing:
                            (generated / "SMS.sta.rpt").write_text(native)
                        return returncode
                    return 0

                with mock.patch.object(build, "ROOT", root), \
                     mock.patch.object(build, "preflight", return_value=["SMS.qsf", "sys/sys_top.sdc"]), \
                     mock.patch.object(build, "git", return_value="a" * 40), \
                     mock.patch.object(build, "latest_upstream_evidence", return_value={"accepted": True}), \
                     mock.patch.object(build, "cleanup_container", return_value={"accepted": True}), \
                     mock.patch.object(build, "run_command", side_effect=command):
                    receipt = build.build_candidate("SMS", output)
                self.assertIs(receipt["compile_and_timing_passed"], accepted)
                self.assertIs(receipt["rbf_generated"], True)
                self.assertIs(receipt["candidate_accepted"], False)
                self.assertIs(receipt["stable_accepted"], False)
                self.assertIs(receipt["physical_cdc_passed"], False)
                self.assertEqual(receipt, json.loads((output / "experimental/BUILD.json").read_text()))
                archived_native = output / "compile-reports/output_files/SMS.sta.rpt"
                if native_missing:
                    self.assertFalse(archived_native.exists(), "Later STA must not masquerade as original flow STA")
                else:
                    self.assertEqual(archived_native.read_text(), native)
                self.assertEqual((output / "multicorner-reports/output_files/SMS.sta.rpt").read_text(), multi)

    def test_existing_evidence_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            (output / "BUILD.json").write_text("old receipt\n")
            with self.assertRaises(RuntimeError):
                build.build_candidate("SMS", output)
            self.assertEqual((output / "BUILD.json").read_text(), "old receipt\n")


if __name__ == "__main__":
    unittest.main()
