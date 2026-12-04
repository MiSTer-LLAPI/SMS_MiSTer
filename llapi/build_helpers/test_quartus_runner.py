# SPDX-License-Identifier: GPL-2.0-or-later
"""Compiler isolation, timeout cleanup and fail-closed version regressions."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_candidate
from build_helpers import quartus_runner as runner

VERSION = "Quartus Prime Shell\nVersion 17.0.2 Build 602 07/19/2017 SJ Lite Edition\n"


class CompilerContainerTests(unittest.TestCase):
    def test_exact_version_and_wrong_versions(self):
        self.assertTrue(runner.version_evidence(VERSION)["accepted"])
        for text in ("", VERSION.replace("17.0.2", "17.1.0"),
                     VERSION.replace("17.0.2", "20.1.1"), VERSION.replace("602", "595"),
                     VERSION.replace("Lite Edition", "Standard Edition"), VERSION + VERSION):
            with self.subTest(text=text):
                self.assertFalse(runner.version_evidence(text)["accepted"])

    def test_command_preserves_absolute_workspace_and_arguments(self):
        workspace = Path("/tmp/SMS checkout with spaces")
        command = ["quartus_sh", "--flow", "compile", "SMS", "-c", "SMS"]
        actual, name = runner.container_command(command, workspace)
        self.assertEqual(actual[:3], ["docker", "run", "--rm"])
        self.assertEqual(actual[actual.index("--name") + 1], name)
        self.assertEqual(actual[actual.index("--mount") + 1],
                         "type=bind,source=/tmp/SMS checkout with spaces,target=/tmp/SMS checkout with spaces")
        self.assertEqual(actual[actual.index("--workdir") + 1], str(workspace))
        self.assertEqual(actual[actual.index("--entrypoint") + 1], "/opt/intelFPGA/quartus/bin/quartus_sh")
        image_index = actual.index(runner.BUILD_IMAGE)
        self.assertEqual(actual[image_index + 1:], command[1:])
        sta, other_name = runner.container_command(["quartus_sta", "SMS", "--multicorner=on"], workspace)
        self.assertNotEqual(name, other_name)
        self.assertIn("/opt/intelFPGA/quartus/bin/quartus_sta", sta)
        self.assertEqual(sta[-2:], ["SMS", "--multicorner=on"])

    def test_rejects_unreviewed_tools_and_ambiguous_mount(self):
        for command, path in ((["bash", "-c", "anything"], "/tmp/work"),
                              (["quartus_sh"], "/tmp/ambiguous,path")):
            with self.assertRaises(ValueError):
                runner.container_command(command, path)

    def test_workflow_uses_same_immutable_image_and_host_python(self):
        workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/llapi12-upstream-refresh.yml").read_text()
        self.assertIn("BUILD_IMAGE: " + runner.BUILD_IMAGE, workflow)
        self.assertIn("python3 llapi/build_candidate.py --revision SMS", workflow)
        self.assertNotIn("-v \"$PWD:/core\"", workflow)

    def test_cleanup_removes_exact_container_or_accepts_already_removed(self):
        for code, stderr in ((0, ""), (1, "Error response from daemon: No such container: sms-test\n")):
            with patch.object(runner.subprocess, "run", return_value=subprocess.CompletedProcess([], code, "", stderr)) as run:
                result = runner.cleanup_container("sms-test")
            self.assertTrue(result["accepted"])
            self.assertEqual(run.call_args.args[0], ["docker", "rm", "--force", "sms-test"])
            self.assertEqual(run.call_args.kwargs["timeout"], 30)

    def test_real_cleanup_failures_remain_rejections(self):
        bad = subprocess.CompletedProcess([], 1, "", "Cannot connect to the Docker daemon")
        with patch.object(runner.subprocess, "run", return_value=bad):
            self.assertFalse(runner.cleanup_container("sms-test")["accepted"])
        with patch.object(runner.subprocess, "run", side_effect=subprocess.TimeoutExpired("docker rm", 30)):
            self.assertFalse(runner.cleanup_container("sms-test")["accepted"])

    def scenario(self, root, version=VERSION, timed_out=False, mutate=False,
                 cleanup_ok=True, change_after_pull=False):
        (root / "sys").mkdir()
        (root / "sys/sys_top.sdc").write_text("# Unchanged native SDC\n")
        original_qsf = b'set_global_assignment -name LAST_QUARTUS_VERSION "17.0.2 Lite Edition"\r\n'
        (root / "SMS.qsf").write_bytes(original_qsf)
        events = []

        def fake_command(command, log, timeout):
            log.write_text("Command: " + " ".join(command) + "\n")
            if command[:2] == ["docker", "pull"]:
                events.append("pull")
                self.assertEqual(command[2], runner.BUILD_IMAGE)
                self.assertGreater(timeout, 30)
                return 0
            if "--version" in command:
                events.append("version")
                log.write_text(version)
                return 0
            events.append("compile")
            if mutate:
                (root / "SMS.qsf").write_bytes(original_qsf.replace(b"17.0.2", b"20.1.1").replace(b"\r\n", b"\n"))
            if timed_out:
                raise subprocess.TimeoutExpired(command, timeout)
            return 1

        def latest(_manifest):
            events.append("latest_upstream")
            return {"accepted": not (change_after_pull and "pull" in events)}

        with patch.object(build_candidate, "ROOT", root), \
             patch.object(build_candidate, "preflight", return_value=["SMS.qsf"]), \
             patch.object(build_candidate, "git", return_value="test-only-commit"), \
             patch.object(build_candidate, "latest_upstream_evidence", side_effect=latest), \
             patch.object(build_candidate, "run_command", side_effect=fake_command), \
             patch.object(build_candidate, "cleanup_container", return_value={"accepted": cleanup_ok}) as cleanup:
            info = build_candidate.build_candidate("SMS", root / "reports")
        self.assertEqual(events[:3], ["latest_upstream", "pull", "latest_upstream"])
        self.assertFalse(info["compile_and_timing_passed"])
        return info, events, cleanup, original_qsf

    def test_upstream_change_during_image_pull_stops_compiler(self):
        with tempfile.TemporaryDirectory() as directory:
            info, events, cleanup, _ = self.scenario(Path(directory), change_after_pull=True)
        self.assertNotIn("version", events)
        self.assertNotIn("compile", events)
        self.assertTrue(info["upstream_before_image_pull"]["accepted"])
        self.assertFalse(info["latest_upstream_passed"])
        self.assertEqual(cleanup.call_count, 0)

    def test_wrong_version_stops_before_compile_and_keeps_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            info, events, cleanup, original = self.scenario(root, version=VERSION.replace("17.0.2", "17.1.0"))
            self.assertNotIn("compile", events)
            self.assertFalse(info["compiler_version_passed"])
            self.assertEqual(cleanup.call_count, 1)
            self.assertEqual(info["changed_tracked_sources"], [])
            self.assertEqual((root / "reports/original-settings/SMS.qsf").read_bytes(), original)
            self.assertEqual((root / "reports/compiled-settings/SMS.qsf").read_bytes(), original)

    def test_timeout_removes_named_container_and_records_actual_command(self):
        with tempfile.TemporaryDirectory() as directory:
            info, events, cleanup, _ = self.scenario(Path(directory), timed_out=True)
        self.assertIn("compile", events)
        self.assertTrue(info["compiler_version_passed"])
        self.assertEqual(cleanup.call_count, 2)
        compile_record = info["commands"][-1]
        self.assertEqual(cleanup.call_args.args[0], compile_record["container_name"])
        self.assertIn(runner.BUILD_IMAGE, compile_record["command"])
        self.assertEqual(compile_record["requested_command"], ["quartus_sh", "--flow", "compile", "SMS", "-c", "SMS"])
        self.assertIsNone(compile_record["returncode"])
        self.assertTrue(compile_record["container_cleanup"]["accepted"])

    def test_cleanup_failure_stops_next_stage(self):
        with tempfile.TemporaryDirectory() as directory:
            info, events, cleanup, _ = self.scenario(Path(directory), cleanup_ok=False)
        self.assertNotIn("compile", events)
        self.assertTrue(any("container cleanup failed" in error for error in info["errors"]))

    def test_tracked_version_and_newline_mutation_is_still_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            info, events, cleanup, original = self.scenario(root, mutate=True)
            self.assertEqual(info["changed_tracked_sources"], ["SMS.qsf"])
            self.assertIn("Tracked source files changed during the build", info["errors"])
            self.assertEqual((root / "reports/original-settings/SMS.qsf").read_bytes(), original)
            self.assertNotEqual((root / "reports/compiled-settings/SMS.qsf").read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
