"""Tests for heimdall.verdict and the v2 JSON Schema."""

import json
import tempfile
import unittest
from pathlib import Path

from heimdall.verdict import (
    append_verdict_log,
    build_verdict,
    render_verdict,
    validate_verdict,
    VerdictValidationError,
)

COUNTS = {"read": 9000, "write": 4000, "open": 2000}
BASE = dict(
    command=["python3", "eval/harmless_behavior.py", "--rounds", "25"],
    counts=COUNTS,
    total_syscalls=sum(COUNTS.values()),
    verdict="CLEAN",
    infected_probability=0.12,
    threshold_used=0.83,
    threshold_rationale="max F1 on out-of-fold probabilities (test)",
    model_version="heimdall-rf-2.0",
    uncertainty_checks_fired=[],
    uncertainty_checks_skipped=["nearest_training_row_too_far"],
    nearest_training_similarity=0.995,
    unknown_feature_share=0.0,
    timestamp="2026-11-28T00:00:00Z",
)


class VerdictTests(unittest.TestCase):
    def test_valid_v2_verdict_passes(self):
        verdict = build_verdict(**BASE)
        validate_verdict(verdict)
        self.assertTrue(verdict["experimental"])
        self.assertTrue(verdict["advisory"])
        self.assertEqual(verdict["schema_version"], "2.0")

    def test_insufficient_data_requires_null_probability(self):
        bad = dict(BASE, verdict="INSUFFICIENT_DATA", infected_probability=0.4)
        with self.assertRaises(VerdictValidationError):
            validate_verdict(build_verdict(**bad))

    def test_insufficient_data_with_null_probability_valid(self):
        verdict = build_verdict(**dict(BASE, verdict="INSUFFICIENT_DATA", infected_probability=None))
        validate_verdict(verdict)

    def test_experimental_and_advisory_are_pinned(self):
        verdict = build_verdict(**BASE)
        tampered = dict(verdict, experimental=False)
        with self.assertRaises(VerdictValidationError):
            validate_verdict(tampered)

    def test_extra_field_rejected(self):
        verdict = build_verdict(**BASE)
        with self.assertRaises(VerdictValidationError):
            validate_verdict(dict(verdict, surprise="field"))

    def test_unknown_check_name_rejected(self):
        verdict = build_verdict(**dict(BASE, uncertainty_checks_fired=["made_up_check"]))
        with self.assertRaises(VerdictValidationError):
            validate_verdict(verdict)

    def test_render_is_single_line_canonical_json(self):
        verdict = build_verdict(**BASE)
        rendered = render_verdict(verdict)
        self.assertNotIn("\n", rendered)
        self.assertEqual(json.loads(rendered)["verdict"], "CLEAN")

    def test_append_verdict_log_writes_jsonl(self):
        verdict = build_verdict(**BASE)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "verdicts.jsonl"
            append_verdict_log(path, verdict)
            append_verdict_log(path, verdict)
            lines = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertEqual(json.loads(line)["schema_version"], "2.0")


if __name__ == "__main__":
    unittest.main()
