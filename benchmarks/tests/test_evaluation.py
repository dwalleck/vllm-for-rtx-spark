"""Exercise the evaluation report through the CLI, without running any candidate."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


HARNESS = Path(__file__).resolve().parents[1] / "evaluation" / "run.py"
CHECK_NAMES = ["csf", "ple", "loader", "windows-build", "stripped-artifacts", "baseline", "basalt"]
PLE_INPUTS = {"code": "ple_inputs_required", "message": "Supply --ple-model, --ple-map, --ple-wheel and --ple-evidence."}


class EvaluationCliTests(unittest.TestCase):
    def run_cli(self, *arguments):
        return subprocess.run(
            [sys.executable, str(HARNESS), *map(str, arguments)],
            capture_output=True, check=False, timeout=10,
        )

    def report(self, result, exit_code):
        self.assertEqual(result.returncode, exit_code, result.stderr.decode(errors="replace"))
        self.assertEqual(result.stderr, b"")
        return json.loads(result.stdout)

    def test_default_reports_all_seven_checks_as_not_run(self):
        result = self.run_cli()
        report = self.report(result, 3)
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["status"], "inconclusive")
        self.assertEqual([item["check"] for item in report["checks"]], CHECK_NAMES)
        for item in report["checks"]:
            self.assertEqual(item["status"], "not_run")
            self.assertEqual(item["evidence"], [])
            self.assertIsNone(item["candidate_version"])
            self.assertEqual(item["failure_reason"]["code"],
                             {"csf": "csf_inputs_required", "ple": "ple_inputs_required",
                              "loader": "loader_inputs_required", "windows-build": "windows_inputs_required",
                              "stripped-artifacts": "stripped_inputs_required"}.get(item["check"], "adapter_not_available"))
        self.assertEqual(result.stdout, self.run_cli().stdout)

    def test_selected_checks_preserve_pins_in_canonical_order_without_passing(self):
        with tempfile.TemporaryDirectory() as directory:
            pins = Path(directory) / "candidate pins.json"
            basalt = {
                "commit": "ed32974855fed0273e84d03ac5e439f047527ea3a",
                "model_pack_sha256": "06ed3577114cbe8bae972d6f0e45792483763056010d136ba5b255cb05718dc0c",
            }
            pins.write_text(json.dumps({"basalt": basalt, "csf": {"release": "0.7.5"}}), encoding="utf-8")
            result = self.run_cli("--check", "basalt", "--check", "csf", "--check", "csf", "--pins", pins)
            reordered = self.run_cli("--pins", pins, "--check", "csf", "--check", "basalt")

        report = self.report(result, 3)
        self.assertEqual(report["status"], "inconclusive")
        self.assertEqual([(r["check"], r["candidate_version"], r["status"]) for r in report["checks"]],
                         [("csf", {"release": "0.7.5"}, "not_run"), ("basalt", basalt, "not_run")])
        self.assertEqual(result.stdout, reordered.stdout)

    def test_wrong_checkpoint_is_not_a_decoder_mismatch_or_a_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            model = Path(directory)
            (model / "model.safetensors.index.json").write_text("{}", encoding="utf-8")
            receipt = model / "details.json"
            args = ("--check", "csf", "--csf-model", model, "--csf-evidence", receipt)
            check = self.report(self.run_cli(*args), 3)["checks"][0]
            self.assertEqual(check["status"], "inconclusive")
            contents = receipt.read_bytes()
            self.assertEqual(json.loads(contents)["completed_passes"], 0)
            self.assertEqual(self.report(self.run_cli(*args), 1)["checks"][0]["failure_reason"]["code"],
                             "csf_evidence_unwritable")
            self.assertEqual(receipt.read_bytes(), contents)

    def test_stripped_check_rejects_wrong_release_before_writing_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pins, receipt = root / "pins.json", root / "receipt.json"
            pins.write_text(json.dumps({"stripped-artifacts": {"release": "wrong"}}), encoding="utf-8")
            report = self.report(self.run_cli(
                "--check", "stripped-artifacts", "--pins", pins, "--stripped-model", root,
                "--stripped-map", root / "map", "--stripped-wheel", root / "wheel", "--stripped-evidence", receipt,
            ), 1)
            self.assertEqual(report["checks"][0]["failure_reason"]["code"], "candidate_pin_mismatch")
            self.assertFalse(receipt.exists())

    def test_baseline_receipt_identifies_the_wheel_in_the_report(self):
        receipt_path = (
            HARNESS.parents[2] / ".scratch/open-source-replacement-evaluation"
            / "baseline-replay/historical-build.json"
        )
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        baseline = {key: receipt[key] for key in ("port_commit", "wheel_sha256")}
        with tempfile.TemporaryDirectory() as directory:
            pins = Path(directory) / "pins.json"
            pins.write_text(json.dumps({"baseline": baseline}), encoding="utf-8")
            report = self.report(self.run_cli("--check", "baseline", "--pins", str(pins)), 3)
        [check] = report["checks"]
        self.assertEqual(check["check"], "baseline")
        self.assertEqual(check["candidate_version"], baseline)
        self.assertEqual(check["status"], "not_run")

    def test_utf8_bom_pin_file_preserves_candidate_version(self):
        with tempfile.TemporaryDirectory() as directory:
            pins = Path(directory) / "pins.json"
            candidate = {"build": "révision"}
            pins.write_text(json.dumps({"baseline": candidate}, ensure_ascii=False), encoding="utf-8-sig")
            result = self.run_cli("--check", "baseline", "--pins", pins)

        report = self.report(result, 3)
        self.assertEqual(report["checks"][0]["candidate_version"], candidate)

    def test_malformed_pin_for_a_selected_check_fails_without_masking_unrun_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            pins = Path(directory) / "pins.json"
            pins.write_text('{"csf": {"release": null}, "ple": {"release": "0.7.5"}}', encoding="utf-8")
            result = self.run_cli("--check", "csf", "--check", "ple", "--pins", pins)

        report = self.report(result, 1)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["checks"], [{
            "check": "csf",
            "status": "fail",
            "evidence": [],
            "candidate_version": None,
            "failure_reason": {
                "code": "candidate_version_invalid",
                "message": "A candidate pin must be a nonempty object with nonblank string keys and values.",
            },
        }, {
            "check": "ple",
            "status": "not_run",
            "evidence": [],
            "candidate_version": {"release": "0.7.5"},
            "failure_reason": PLE_INPUTS,
        }])

    def test_ple_does_not_touch_map_or_receipt_for_wrong_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pins = root / "pins.json"
            pins.write_text('{"ple":{"release":"wrong"}}', encoding="utf-8")
            output = root / "details.json"
            result = self.run_cli("--check", "ple", "--ple-map", root / "absent",
                                  "--ple-model", root, "--ple-evidence", output,
                                  "--ple-wheel", root / "absent.whl", "--pins", pins)
            check = self.report(result, 1)["checks"][0]
            self.assertEqual(check["failure_reason"]["code"], "candidate_pin_mismatch")
            self.assertFalse(output.exists())

    def test_loader_rejects_partial_inputs_before_reading_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "unused.json"
            result = self.run_cli("--check", "loader", "--loader-evidence", output)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, b"")
            self.assertFalse(output.exists())

    def test_unreadable_or_invalid_pin_file_produces_structured_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            pins = Path(directory) / "pins.json"
            cases = (
                (None, "pin_file_unreadable"),
                (b"\xff", "pin_file_invalid"),
                (b"{", "pin_file_invalid"),
                (b"[]", "pin_file_invalid"),
                (b'{"windows": {"release": "0.7.5"}}', "pin_file_invalid"),
                (b'{"csf": {"release": "0.7.5", "release": "0.7.6"}}', "pin_file_invalid"),
            )
            for contents, code in cases:
                with self.subTest(contents=contents):
                    if contents is not None:
                        pins.write_bytes(contents)
                    report = self.report(self.run_cli("--check", "baseline", "--pins", pins), 1)
                    self.assertEqual(report["status"], "fail")
                    self.assertEqual(len(report["checks"]), 1)
                    check = report["checks"][0]
                    self.assertEqual(check["check"], "baseline")
                    self.assertEqual(check["status"], "fail")
                    self.assertEqual(check["evidence"], [])
                    self.assertIsNone(check["candidate_version"])
                    self.assertEqual(check["failure_reason"]["code"], code)
                    self.assertTrue(check["failure_reason"]["message"])

    def test_unknown_check_is_a_usage_error_not_an_evaluation_result(self):
        result = self.run_cli("--check", "unknown")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")
        self.assertIn(b"invalid choice", result.stderr)
