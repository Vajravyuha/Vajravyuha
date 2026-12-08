"""Tests for the three-way decision logic."""

import unittest

import numpy as np

from heimdall.decision import (
    CHECK_NEAREST_TOO_FAR,
    CHECK_TOTAL_BELOW_TRAINING_MIN,
    CHECK_UNKNOWN_FEATURE_SHARE,
    decide,
    unknown_feature_share,
)

FEATURES = ["read", "write", "open"]
METADATA = {
    "feature_names": FEATURES,
    "alert_threshold": 0.9,
    "threshold_rationale": "test threshold",
    "model_version": "test-model",
    "training_min_total_syscalls": 14389,
    "nn_similarity_threshold": 0.5,
    "unknown_feature_share_threshold": 0.05,
    "known_excluded_features": ["unlinkat"],
}


def counts_for(dominant: str, n_features=3) -> dict[str, int]:
    counts = {name: 0 for name in FEATURES}
    counts[dominant] = 20000
    for name in FEATURES:
        if name != dominant:
            counts[name] = 100
    return counts


class DecisionTests(unittest.TestCase):
    def test_insufficient_data_below_floor(self):
        result = decide(
            counts={"read": 100},
            total_syscalls=100,
            probability=0.99,
            feature_names=FEATURES,
            metadata=METADATA,
            reference=None,
            min_syscalls=5000,
            alert_threshold=0.9,
        )
        self.assertEqual(result["verdict"], "INSUFFICIENT_DATA")
        self.assertIsNone(result["infected_probability"])

    def test_infected_when_probability_high_and_no_checks(self):
        result = decide(
            counts=counts_for("read"),
            total_syscalls=20000,
            probability=0.95,
            feature_names=FEATURES,
            metadata=METADATA,
            reference=None,  # reference missing -> check skipped, not fired
            alert_threshold=0.9,
        )
        self.assertEqual(result["verdict"], "INFECTED")
        self.assertEqual(result["uncertainty_checks_fired"], [])
        self.assertIn(CHECK_NEAREST_TOO_FAR, result["uncertainty_checks_skipped"])

    def test_clean_below_threshold(self):
        result = decide(
            counts=counts_for("read"),
            total_syscalls=20000,
            probability=0.10,
            feature_names=FEATURES,
            metadata=METADATA,
            reference=None,
            alert_threshold=0.9,
        )
        self.assertEqual(result["verdict"], "CLEAN")

    def test_check_a_total_below_training_min_fires(self):
        result = decide(
            counts={"read": 7000, "write": 100, "open": 100},
            total_syscalls=7200,
            probability=0.99,
            feature_names=FEATURES,
            metadata=METADATA,
            reference=None,
            alert_threshold=0.9,
        )
        self.assertEqual(result["verdict"], "UNCERTAIN")
        self.assertIn(CHECK_TOTAL_BELOW_TRAINING_MIN, result["uncertainty_checks_fired"])

    def test_check_c_unknown_feature_share_fires(self):
        counts = {"read": 5000, "write": 100, "open": 100, "syscall_99999": 3000}
        result = decide(
            counts=counts,
            total_syscalls=8200,
            probability=0.99,
            feature_names=FEATURES,
            metadata=METADATA,
            reference=None,
            alert_threshold=0.9,
        )
        self.assertEqual(result["verdict"], "UNCERTAIN")
        self.assertIn(CHECK_UNKNOWN_FEATURE_SHARE, result["uncertainty_checks_fired"])
        self.assertGreater(result["unknown_feature_share"], 0.05)

    def test_unlinkat_is_treated_as_known(self):
        counts = {"read": 5000, "write": 100, "open": 100, "unlinkat": 4000}
        share, unknown = unknown_feature_share(counts, FEATURES)
        self.assertEqual(unknown, 0)
        self.assertEqual(share, 0.0)

    def test_check_b_far_from_training_fires(self):
        # Live row is pure "write+open"; reference is pure "read" -> cosine 0
        reference = np.array([[0.6, 0.1, 0.1]], dtype=np.float32)
        result = decide(
            counts={"read": 1, "write": 15000, "open": 5000},
            total_syscalls=15002,
            probability=0.95,
            feature_names=FEATURES,
            metadata=METADATA,
            reference=reference,
            alert_threshold=0.9,
        )
        self.assertEqual(result["verdict"], "UNCERTAIN")
        self.assertIn(CHECK_NEAREST_TOO_FAR, result["uncertainty_checks_fired"])
        self.assertLess(result["nearest_training_similarity"], METADATA["nn_similarity_threshold"])

    def test_check_b_near_row_does_not_fire(self):
        counts = counts_for("read")
        reference = np.array([[0.6, 0.1, 0.1]], dtype=np.float32)
        result = decide(
            counts=counts,
            total_syscalls=20000,
            probability=0.95,
            feature_names=FEATURES,
            metadata=METADATA,
            reference=reference,
            alert_threshold=0.9,
        )
        self.assertNotIn(CHECK_NEAREST_TOO_FAR, result["uncertainty_checks_fired"])
        self.assertEqual(result["verdict"], "INFECTED")


if __name__ == "__main__":
    unittest.main()
