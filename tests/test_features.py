"""Tests for heimdall.features shared preprocessing."""

import unittest
from pathlib import Path

import numpy as np

from heimdall.features import (
    DROPPED_SYSCALL,
    build_feature_row,
    drop_unlinkat,
    feature_names_from_csv,
    feature_names_from_model,
)


class FeatureMathTests(unittest.TestCase):
    def test_log1p_then_divide_by_row_sum(self):
        names = ["read", "write", "open"]
        counts = {"read": 10, "write": 0, "open": 100}
        row = build_feature_row(counts, names)
        logged = np.log1p(np.array([[10.0, 0.0, 100.0]]))
        expected = logged / logged.sum()
        np.testing.assert_allclose(row, expected)

    def test_missing_syscall_is_zero(self):
        names = ["read", "write"]
        row = build_feature_row({"read": 5}, names)
        logged = np.log1p(np.array([[5.0, 0.0]]))
        np.testing.assert_allclose(row, logged / logged.sum())

    def test_unlinkat_is_dropped(self):
        names = ["read", "write"]
        row = build_feature_row({"read": 1, "write": 1, "unlinkat": 999999}, names)
        logged = np.log1p(np.array([[1.0, 1.0]]))
        np.testing.assert_allclose(row, logged / logged.sum())

    def test_zero_sum_row_is_safe(self):
        row = build_feature_row({"read": 0, "write": 0}, ["read", "write"])
        np.testing.assert_allclose(row, np.zeros((1, 2)))

    def test_negative_count_raises(self):
        with self.assertRaises(ValueError):
            build_feature_row({"read": -1}, ["read"])

    def test_larger_counts_do_not_change_ranking_of_features(self):
        # log1p is compressive, not scale-invariant: multiplying every count
        # must not move the dominant feature to another column.
        row = build_feature_row({"read": 10000, "write": 30000}, ["read", "write"])
        self.assertGreater(row[0, 1], row[0, 0])


class FeatureNamesTests(unittest.TestCase):
    def test_feature_names_drop_label_and_unlinkat_only(self):
        header = ["read", DROPPED_SYSCALL, "write", "label"]
        self.assertEqual(feature_names_from_csv(header), ["read", "write"])

    def test_model_with_unlinkat_is_rejected(self):
        class FakeModel:
            feature_names_in_ = np.array(["read", DROPPED_SYSCALL])

        with self.assertRaises(ValueError):
            feature_names_from_model(FakeModel())

    def test_drop_unlinkat_copies(self):
        counts = {"unlinkat": 3, "read": 1}
        self.assertEqual(drop_unlinkat(counts), {"read": 1})
        self.assertIn("unlinkat", counts)  # original untouched


if __name__ == "__main__":
    unittest.main()
