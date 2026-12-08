"""Tests for heimdall.integrity SHA-256 pinning."""

import json
import tempfile
import unittest
from pathlib import Path

from heimdall.integrity import (
    METADATA_FILENAME,
    MODEL_FILENAME,
    ModelIntegrityError,
    sha256_file,
    verify_bundle,
)


class IntegrityTests(unittest.TestCase):
    def _make_bundle(self, directory: Path, model_bytes: bytes = b"fake-model") -> dict:
        model_path = directory / MODEL_FILENAME
        model_path.write_bytes(model_bytes)
        metadata = {
            "model_version": "test",
            "model_sha256": sha256_file(model_path),
            "reference_sha256": None,  # optional; absent file is allowed
        }
        # reference_sha256 pinned to nothing => omit; verify_bundle allows absent reference
        metadata.pop("reference_sha256")
        (directory / METADATA_FILENAME).write_text(json.dumps(metadata), encoding="utf-8")
        return metadata

    def test_matching_pin_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            self._make_bundle(directory)
            metadata = verify_bundle(directory)
            self.assertEqual(metadata["model_version"], "test")

    def test_tampered_model_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            self._make_bundle(directory)
            (directory / MODEL_FILENAME).write_bytes(b"tampered")
            with self.assertRaises(ModelIntegrityError):
                verify_bundle(directory)

    def test_missing_model_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            self._make_bundle(directory)
            (directory / MODEL_FILENAME).unlink()
            with self.assertRaises(ModelIntegrityError):
                verify_bundle(directory)

    def test_missing_metadata_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ModelIntegrityError):
                verify_bundle(Path(tmp))

    def test_metadata_without_sha256_key_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / MODEL_FILENAME).write_bytes(b"fake-model")
            (directory / METADATA_FILENAME).write_text(json.dumps({"model_version": "x"}), encoding="utf-8")
            with self.assertRaises(ModelIntegrityError):
                verify_bundle(directory)

    def test_pinned_but_tampered_reference_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            metadata = self._make_bundle(directory)
            reference = directory / "train_reference.npz"
            reference.write_bytes(b"reference")
            metadata["reference_sha256"] = sha256_file(reference)
            (directory / METADATA_FILENAME).write_text(json.dumps(metadata), encoding="utf-8")
            reference.write_bytes(b"tampered-reference")
            with self.assertRaises(ModelIntegrityError):
                verify_bundle(directory)


if __name__ == "__main__":
    unittest.main()
