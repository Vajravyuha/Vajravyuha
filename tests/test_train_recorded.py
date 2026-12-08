"""End-to-end tests for heimdall.train_recorded on synthetic datasets."""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from heimdall import train_recorded
from heimdall.integrity import METADATA_FILENAME, MODEL_FILENAME, verify_bundle


def write_dataset(path: Path, *, separable: bool) -> None:
    """4 programs x 6 reps; syscall signatures either trivially separable or identical."""
    programs = {
        # Normals: memory/read dominated, never rename/unlink.
        "norm_read": ("NORMAL", {"read": 700, "mmap": 200, "write": 100}),
        "norm_mmap": ("NORMAL", {"read": 150, "mmap": 700, "write": 150}),
        "norm_balanced": ("NORMAL", {"read": 400, "mmap": 400, "write": 200}),
        "norm_brk": ("NORMAL", {"brk": 100, "read": 500, "mmap": 400}),
        # Suspicious: every program performs heavy rename/unlink churn (shared
        # family signature), differing in a secondary signature.
        "susp_rename": ("SUSPICIOUS_SCRIPT", {"rename": 450, "unlink": 150, "read": 400}),
        "susp_clone": ("SUSPICIOUS_SCRIPT", {"rename": 320, "unlink": 230, "clone": 300, "write": 200}),
        "susp_exec": ("SUSPICIOUS_SCRIPT", {"rename": 300, "unlink": 200, "execve": 250, "read": 250}),
        "susp_openat": ("SUSPICIOUS_SCRIPT", {"unlink": 400, "rename": 250, "openat": 350}),
    }
    if not separable:
        # All programs look identical -> no learnable signal.
        programs = {name: (label, {"read": 500, "write": 300, "openat": 200})
                    for name, (label, _) in programs.items()}
    header = ["read", "write", "mmap", "brk", "rename", "unlink", "openat", "clone", "execve", "label", "program"]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        for name, (label, counts) in programs.items():
            for rep in range(6):
                jitter = rep  # small deterministic jitter keeps rows non-identical
                row = [counts.get(col, 0) + jitter for col in header[:-2]]
                writer.writerow([*row, label, name])


def run_training(dataset: Path, outdir: Path, report: Path):
    argv = [
        "--data", str(dataset),
        "--outdir", str(outdir),
        "--report", str(report),
        "--skip-live-fa",
    ]
    code = train_recorded.main(argv)
    assert code == 0
    return json.loads(report.read_text(encoding="utf-8"))


class TrainRecordedTests(unittest.TestCase):
    def test_separable_dataset_passes_gate_and_ships_verified_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            dataset = Path(tmp) / "data.csv"
            outdir = Path(tmp) / "models"
            report = Path(tmp) / "report.json"
            write_dataset(dataset, separable=True)
            result = run_training(dataset, outdir, report)

            self.assertTrue(result["ship_gate"]["ship_model"], result)
            self.assertGreaterEqual(result["metrics_heldout_grouped"]["mean_f1"], 0.85)
            self.assertTrue((outdir / MODEL_FILENAME).is_file())
            self.assertTrue((outdir / METADATA_FILENAME).is_file())
            # Bundle verifies: SHA-256 pins match what was written.
            metadata = verify_bundle(outdir)
            self.assertEqual(metadata["model_version"], "heimdall-recorded-1.0")
            self.assertIn("model_sha256", metadata)
            self.assertEqual(len(metadata["model_sha256"]), 64)
            self.assertIn("nn_similarity_threshold", metadata)

    def test_unlearnable_dataset_fails_gate_and_ships_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            dataset = Path(tmp) / "data.csv"
            outdir = Path(tmp) / "models"
            report = Path(tmp) / "report.json"
            write_dataset(dataset, separable=False)
            result = run_training(dataset, outdir, report)

            self.assertFalse(result["ship_gate"]["ship_model"])
            self.assertFalse(outdir.exists())  # nothing shipped
            self.assertEqual(result["live_false_alarm_check"]["measured"], False)  # skipped explicitly

    def test_missing_dataset_is_a_clean_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = train_recorded.main([
                "--data", str(Path(tmp) / "absent.csv"),
                "--outdir", str(Path(tmp) / "models"),
                "--report", str(Path(tmp) / "report.json"),
                "--skip-live-fa",
            ])
            self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
