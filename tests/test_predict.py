"""Tests for heimdall.predict: integrity-verified loading and batch scoring."""

import csv
import tempfile
import unittest
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from heimdall.integrity import METADATA_FILENAME, MODEL_FILENAME, ModelIntegrityError, sha256_file
from heimdall.predict import (
    alert_threshold,
    infected_probability,
    load_bundle,
    predict_counts,
    predict_csv,
)

import json


def build_tiny_artifacts(directory: Path) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)
    x = pd.DataFrame(
        {
            "read": rng.random(40),
            "write": rng.random(40),
            "open": rng.random(40),
        }
    )
    y = np.array(["CLEAN"] * 20 + ["INFECTED"] * 20)
    model = LogisticRegression(max_iter=200, random_state=7).fit(x, y)
    model_path = directory / MODEL_FILENAME
    joblib.dump(model, model_path)
    metadata = {
        "model_version": "tiny-test-model",
        "feature_names": ["read", "write", "open"],
        "alert_threshold": 0.6,
        "threshold_rationale": "unit-test rationale",
        "model_sha256": sha256_file(model_path),
    }
    (directory / METADATA_FILENAME).write_text(json.dumps(metadata), encoding="utf-8")
    return metadata


class LoadBundleTests(unittest.TestCase):
    def test_load_bundle_verifies_and_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "artifacts"
            metadata = build_tiny_artifacts(directory)
            model, loaded = load_bundle(directory)
            self.assertEqual(loaded["model_version"], "tiny-test-model")
            self.assertEqual(list(model.classes_), ["CLEAN", "INFECTED"])

    def test_tampered_bundle_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "artifacts"
            build_tiny_artifacts(directory)
            (directory / MODEL_FILENAME).write_bytes(b"tampered pickle bytes")
            with self.assertRaises(ModelIntegrityError):
                load_bundle(directory)


class PredictTests(unittest.TestCase):
    def test_infected_probability_is_in_unit_interval(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "artifacts"
            build_tiny_artifacts(directory)
            model, _ = load_bundle(directory)
            probability = infected_probability(model, {"read": 100, "write": 200, "open": 50})
            self.assertGreaterEqual(probability, 0.0)
            self.assertLessEqual(probability, 1.0)

    def test_predict_counts_with_metadata_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "artifacts"
            metadata = build_tiny_artifacts(directory)
            model, _ = load_bundle(directory)
            metadata = dict(
                metadata,
                training_min_total_syscalls=0,
                unknown_feature_share_threshold=1.0,
            )
            verdict, probability = predict_counts(
                {"read": 8000, "write": 12000, "open": 2000}, model, metadata=metadata
            )
            self.assertIn(verdict, {"CLEAN", "INFECTED", "UNCERTAIN"})
            self.assertIsNotNone(probability)

    def test_predict_counts_insufficient_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "artifacts"
            metadata = build_tiny_artifacts(directory)
            model, _ = load_bundle(directory)
            verdict, probability = predict_counts(
                {"read": 10, "write": 10, "open": 10}, model, metadata=metadata
            )
            self.assertEqual(verdict, "INSUFFICIENT_DATA")
            self.assertIsNone(probability)

    def test_alert_threshold_falls_back_with_loud_rationale(self):
        threshold, rationale = alert_threshold({})
        self.assertEqual(threshold, 0.5)
        self.assertIn("fallback", rationale)

    def test_predict_csv_writes_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "artifacts"
            build_tiny_artifacts(directory)
            csv_path = Path(tmp) / "input.csv"
            with csv_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(["read", "write", "open", "label"])
                writer.writerow([100, 200, 50, "CLEAN"])
                writer.writerow([10, 10, 10, "INFECTED"])
            out = Path(tmp) / "out.csv"
            predict_csv(csv_path, directory, None, out)
            rows = list(csv.DictReader(out.open(newline="", encoding="utf-8")))
            self.assertEqual(len(rows), 2)
            self.assertIn(rows[0]["verdict"], {"CLEAN", "INFECTED", "UNCERTAIN", "INSUFFICIENT_DATA"})
            self.assertEqual(rows[1]["verdict"], "INSUFFICIENT_DATA")  # 30 calls << 5000 floor


if __name__ == "__main__":
    unittest.main()
