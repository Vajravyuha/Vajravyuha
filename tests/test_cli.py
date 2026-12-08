"""End-to-end scan tests with a stubbed collector and stubbed model."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from heimdall import cli
from heimdall.collector import CollectionResult
from heimdall.verdict import validate_verdict

FEATURES = ["read", "write", "open"]


class StubModel:
    """Minimal stand-in with the sklearn attributes heimdall relies on."""

    feature_names_in_ = np.array(FEATURES)
    classes_ = np.array(["CLEAN", "INFECTED"])

    def __init__(self, infected_probability: float):
        self._p = infected_probability

    def predict_proba(self, frame):
        return np.array([[1.0 - self._p, self._p]])


def make_metadata(**overrides):
    metadata = {
        "model_version": "test-model",
        "feature_names": FEATURES,
        "alert_threshold": 0.8,
        "threshold_rationale": "test threshold rationale",
        "training_min_total_syscalls": 14389,
        "nn_similarity_threshold": 0.5,
        "unknown_feature_share_threshold": 0.05,
        "known_excluded_features": ["unlinkat"],
    }
    metadata.update(overrides)
    return metadata


def big_counts():
    # totals must clear the 14,389 training-minimum check (a): 20,100 calls
    return {"read": 10000, "write": 10000, "open": 100}


class ScanTests(unittest.TestCase):
    def _run_scan(self, *, counts, probability, metadata=None, min_syscalls=5000):
        total = sum(counts.values())
        result = CollectionResult(counts=dict(counts), total_syscalls=total, returncode=0, cgroup="/tmp/fake")
        model = StubModel(probability)
        metadata = metadata or make_metadata()
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "verdicts.jsonl"
            with mock.patch.object(cli, "load_bundle", return_value=(model, metadata)), \
                 mock.patch.object(cli, "load_reference", return_value=None):
                verdict = cli.scan(
                    ["python3", "harmless.py"],
                    artifacts_dir=Path(tmp),
                    min_syscalls=min_syscalls,
                    log_path=log_path,
                    collect_fn=lambda command: result,
                    deliver=False,
                )
            logged = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
        validate_verdict(verdict)
        self.assertEqual(logged, [json.loads(json.dumps(verdict, sort_keys=True))])
        return verdict

    def test_infected_verdict(self):
        verdict = self._run_scan(counts=big_counts(), probability=0.95)
        self.assertEqual(verdict["verdict"], "INFECTED")
        self.assertTrue(verdict["advisory"])
        self.assertTrue(verdict["experimental"])
        self.assertEqual(verdict["threshold_used"], 0.8)

    def test_clean_verdict(self):
        verdict = self._run_scan(counts=big_counts(), probability=0.05)
        self.assertEqual(verdict["verdict"], "CLEAN")

    def test_insufficient_data_verdict(self):
        verdict = self._run_scan(counts={"read": 100}, probability=0.99)
        self.assertEqual(verdict["verdict"], "INSUFFICIENT_DATA")
        self.assertIsNone(verdict["infected_probability"])

    def test_uncertain_when_below_training_min(self):
        counts = {"read": 7000, "write": 100, "open": 100}
        verdict = self._run_scan(counts=counts, probability=0.99)
        self.assertEqual(verdict["verdict"], "UNCERTAIN")
        self.assertIn("total_below_training_min", verdict["uncertainty_checks_fired"])
        self.assertEqual(verdict["infected_probability"], 0.99)

    def test_uncertain_when_foreign_syscalls_dominate(self):
        counts = {"read": 11000, "write": 100, "open": 100, "syscall_99999": 4000}
        verdict = self._run_scan(counts=counts, probability=0.99)
        self.assertEqual(verdict["verdict"], "UNCERTAIN")
        self.assertIn("unknown_feature_share", verdict["uncertainty_checks_fired"])

    def test_threshold_override_is_respected(self):
        model_p = 0.5
        verdict = self._run_scan(counts=big_counts(), probability=model_p)
        # default metadata threshold 0.8 -> CLEAN at 0.5
        self.assertEqual(verdict["verdict"], "CLEAN")


if __name__ == "__main__":
    unittest.main()
