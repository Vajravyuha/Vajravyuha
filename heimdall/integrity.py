"""SHA-256 integrity checks for the saved model bundle.

``joblib`` files are pickles: loading one executes arbitrary code.  Heimdall
therefore pins the expected SHA-256 of the model file in the metadata file
and refuses to load the model when the digest does not match.  The reference
feature matrix used for the nearest-training-row check is pinned the same
way.

This detects corruption and tampering of the *file on disk*.  It is not a
signature, and it does not protect against an attacker who can rewrite both
the model and the metadata.  For that, sign the metadata or fetch artifacts
from an authenticated store.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

MODEL_FILENAME = "heimdall_final_rf.joblib"
METADATA_FILENAME = "model_metadata.json"
REFERENCE_FILENAME = "train_reference.npz"


class ModelIntegrityError(RuntimeError):
    """Raised when a saved artifact does not match its pinned SHA-256."""


def sha256_file(path: Path | str) -> str:
    """Return the hex SHA-256 of ``path``, reading it in 1 MiB chunks."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _pinned(metadata: dict, key: str) -> str:
    value = metadata.get(key)
    if not isinstance(value, str) or len(value) != 64:
        raise ModelIntegrityError(
            f"model_metadata.json has no valid {key!r} (expected 64 hex chars); "
            "retrain with heimdall.train so the artifact is pinned."
        )
    return value


def verify_file_against_metadata(
    path: Path, metadata: dict, key: str, *, required: bool = True
) -> str | None:
    """Return the actual digest, or raise if it does not match ``metadata[key]``.

    When ``required`` is false (e.g. an optional reference file), a *missing*
    file returns ``None`` instead of raising, but a present-but-mismatched
    file still refuses to load.
    """
    if not path.is_file():
        if required:
            raise ModelIntegrityError(f"Required artifact {path} is missing")
        return None
    actual = sha256_file(path)
    expected = _pinned(metadata, key)
    if actual != expected:
        raise ModelIntegrityError(
            f"SHA-256 mismatch for {path.name}: expected {expected}, got {actual}. "
            "The file was modified after training; refusing to load it."
        )
    return actual


def verify_bundle(directory: str | Path) -> dict:
    """Verify every pinned artifact in ``directory`` and return the metadata.

    Raises :class:`ModelIntegrityError` before any pickle is loaded.
    """
    directory = Path(directory)
    metadata_path = directory / METADATA_FILENAME
    if not metadata_path.is_file():
        raise ModelIntegrityError(f"Metadata file {metadata_path} is missing")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    verify_file_against_metadata(directory / MODEL_FILENAME, metadata, "model_sha256", required=True)
    # The reference matrix is optional at load time (UNCERTAIN check b is
    # reported as skipped when absent) but never loads if it fails its pin.
    verify_file_against_metadata(
        directory / REFERENCE_FILENAME, metadata, "reference_sha256", required=False
    )
    return metadata
