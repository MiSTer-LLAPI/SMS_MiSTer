# SPDX-License-Identifier: GPL-2.0-or-later
"""Offline rejection fixtures for the live upstream gate; no FPGA is compiled."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_candidate as build
from build_helpers import latest_upstream as upstream


def manifest_data():
    return {
        "schema_version": 1,
        "upstream_repository": upstream.UPSTREAM_REPOSITORY,
        "upstream_branch": "master", "upstream_commit": upstream.UPSTREAM_SHA,
        "original_llapi_repository": "MiSTer-LLAPI/SMS_MiSTer",
        "original_llapi_commit": upstream.LEGACY_SHA,
    }


def remote_result(commit=upstream.UPSTREAM_SHA, returncode=0, stdout=None):
    if stdout is None:
        stdout = commit + "\t" + upstream.UPSTREAM_REF + "\n"
    return subprocess.CompletedProcess([], returncode, stdout, "query fixture")


class LatestUpstreamGates(unittest.TestCase):
    def test_exact_live_ref_and_reviewed_manifest_are_required(self):
        with tempfile.TemporaryDirectory() as temporary:
            manifest = Path(temporary) / "UPSTREAM.json"
            manifest.write_text(json.dumps(manifest_data()))
            with mock.patch.object(upstream.subprocess, "run", return_value=remote_result()) as query:
                result = upstream.latest_upstream_evidence(manifest)
            self.assertTrue(result["accepted"])
            self.assertEqual(result["observed_upstream_commit"], upstream.UPSTREAM_SHA)
            self.assertEqual(result["manifest_sha256"], build.sha256(manifest))
            self.assertEqual(query.call_args.args[0], [
                "git", "ls-remote", "--exit-code", "--refs", upstream.REMOTE_URL, "refs/heads/master"])
            self.assertEqual(query.call_args.kwargs["timeout"], 45)
            self.assertEqual(query.call_args.kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")

    def test_changed_unavailable_or_ambiguous_remote_is_rejected(self):
        valid = upstream.UPSTREAM_SHA + "\t" + upstream.UPSTREAM_REF + "\n"
        cases = [
            ("new_commit", remote_result("a" * 40)),
            ("network_failure", remote_result(returncode=128)),
            ("missing_branch", remote_result(returncode=2, stdout="")),
            ("empty", remote_result(stdout="")),
            ("wrong_branch", remote_result(stdout=valid.replace("master", "other"))),
            ("duplicate", remote_result(stdout=valid + valid)),
            ("malformed_hash", remote_result(stdout=valid.replace(upstream.UPSTREAM_SHA, "a" * 39))),
        ]
        with tempfile.TemporaryDirectory() as temporary:
            manifest = Path(temporary) / "UPSTREAM.json"
            manifest.write_text(json.dumps(manifest_data()))
            for name, response in cases:
                with self.subTest(case=name), mock.patch.object(upstream.subprocess, "run", return_value=response):
                    result = upstream.latest_upstream_evidence(manifest)
                    self.assertFalse(result["accepted"])
                    self.assertIn("error", result)
            for error in (subprocess.TimeoutExpired(["git"], 45), OSError("git unavailable")):
                with self.subTest(error=type(error).__name__), mock.patch.object(upstream.subprocess, "run", side_effect=error):
                    self.assertFalse(upstream.latest_upstream_evidence(manifest)["accepted"])

    def test_changed_or_missing_provenance_never_queries_another_repository(self):
        with tempfile.TemporaryDirectory() as temporary:
            manifest = Path(temporary) / "UPSTREAM.json"
            for key, wrong in (("schema_version", 2), ("upstream_repository", "other/repository"),
                               ("upstream_branch", "other"), ("upstream_commit", "a" * 40),
                               ("original_llapi_repository", "other/legacy"), ("original_llapi_commit", "b" * 40)):
                data = manifest_data()
                data[key] = wrong
                manifest.write_text(json.dumps(data))
                with self.subTest(field=key), mock.patch.object(upstream.subprocess, "run") as query:
                    self.assertFalse(upstream.latest_upstream_evidence(manifest)["accepted"])
                    query.assert_not_called()
            for invalid in ("invalid JSON", "[]", "{}"):
                manifest.write_text(invalid)
                with self.subTest(document=invalid), mock.patch.object(upstream.subprocess, "run") as query:
                    self.assertFalse(upstream.latest_upstream_evidence(manifest)["accepted"])
                    query.assert_not_called()
            manifest.unlink()
            with mock.patch.object(upstream.subprocess, "run") as query:
                self.assertFalse(upstream.latest_upstream_evidence(manifest)["accepted"])
                query.assert_not_called()

    def test_changed_upstream_stops_quartus_and_preserves_rejection_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "source"
            (root / "sys").mkdir(parents=True)
            (root / "llapi").mkdir()
            (root / "sys/sys_top.sdc").write_text("# fixture\n")
            (root / "SMS.qsf").write_text("# fixture\n")
            (root / "llapi/UPSTREAM.json").write_text(json.dumps(manifest_data()))
            output = Path(temporary) / "evidence"
            with mock.patch.object(build, "ROOT", root), \
                 mock.patch.object(build, "preflight", return_value=["SMS.qsf", "sys/sys_top.sdc", "llapi/UPSTREAM.json"]), \
                 mock.patch.object(build, "git", return_value="c" * 40), \
                 mock.patch.object(upstream.subprocess, "run", return_value=remote_result("a" * 40)), \
                 mock.patch.object(build, "run_command") as quartus:
                result = build.build_candidate("SMS", output)
            quartus.assert_not_called()
            self.assertFalse(result["latest_upstream_passed"])
            self.assertFalse(result["compile_and_timing_passed"])
            self.assertFalse(result["rbf_generated"])
            self.assertEqual(result["commands"], [])
            self.assertEqual(result["latest_upstream"], json.loads((output / "UPSTREAM-LATEST.json").read_text()))
            self.assertEqual(result, json.loads((output / "BUILD.json").read_text()))

    def test_both_pinned_ancestors_are_still_required(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for suffix in (".qsf", ".qpf"):
                (root / ("SMS" + suffix)).write_text("# fixture\n")
            for missing, replies in (("upstream", [1]), ("legacy LLAPI", [0, 1])):
                with self.subTest(missing=missing), mock.patch.object(build, "ROOT", root), \
                     mock.patch.dict(os.environ, {}, clear=True), \
                     mock.patch.object(build, "git", return_value=""), \
                     mock.patch.object(build.subprocess, "run", side_effect=[remote_result(returncode=code) for code in replies]) as check:
                    with self.assertRaisesRegex(RuntimeError, missing + " base is not an ancestor"):
                        build.preflight("SMS")
                    expected = [["git", "merge-base", "--is-ancestor", sha, "HEAD"]
                                for sha in (upstream.UPSTREAM_SHA, upstream.LEGACY_SHA)][:len(replies)]
                    self.assertEqual([call.args[0] for call in check.call_args_list], expected)


if __name__ == "__main__":
    unittest.main()
