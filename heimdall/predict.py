"""Batch/scoring helper.  All preprocessing goes through heimdall.features.

Loading the model verifies the SHA-256 pins recorded in model_metadata.json
before any pickle is unpickled; a mismatch raises ModelIntegrityError and the
model is not loaded.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections.abc import Mapping, Sequence
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from heimdall.decision import decide
from heimdall.features import build_feature_row, feature_names_from_model
from heimdall.integrity import (
    METADATA_FILENAME,
    MODEL_FILENAME,
    REFERENCE_FILENAME,
    ModelIntegrityError,
    verify_bundle,
)

DEFAULT_THRESHOLD = 0.5  # fallback only; production uses metadata["alert_threshold"]


def load_bundle(artifacts_dir: str | Path = Path("artifacts")) -> tuple[object, dict]:
    """Verify pins, then load the model and metadata from one directory."""
    directory = Path(artifacts_dir)
    metadata = verify_bundle(directory)  # raises ModelIntegrityError on mismatch
    model = joblib.load(directory / MODEL_FILENAME)
    return model, metadata


def load_reference(artifacts_dir: str | Path = Path("artifacts")) -> np.ndarray | None:
    """Load the L2-normalised training reference matrix, or None if absent."""
    directory = Path(artifacts_dir)
    path = directory / REFERENCE_FILENAME
    if not path.is_file():
        return None
    with np.load(path) as data:
        return data["matrix"].astype(np.float32)


def alert_threshold(metadata: Mapping[str, object]) -> tuple[float, str]:
    """Return (threshold, rationale) recorded at calibration time."""
    threshold = metadata.get("alert_threshold")
    rationale = metadata.get("threshold_rationale")
    if isinstance(threshold, (int, float)) and isinstance(rationale, str) and rationale:
        return float(threshold), rationale
    return (
        DEFAULT_THRESHOLD,
        "fallback: metadata has no calibrated alert_threshold; using the unsafe "
        "0.5 default. Retrain with heimdall.train.",
    )


def infected_probability(model: object, counts: Mapping[str, int]) -> float:
    """Return calibrated P(INFECTED) for one complete run using shared preprocessing."""
    names = feature_names_from_model(model)
    row = build_feature_row(counts, names)
    # Keep sklearn's feature names so prediction never uses a wrong column order.
    probabilities = model.predict_proba(pd.DataFrame(row, columns=names))[0]
    classes = list(model.classes_)
    return float(probabilities[classes.index("INFECTED")])


def predict_counts(
    counts: Mapping[str, int],
    model: object,
    threshold: float | None = None,
    *,
    total_syscalls: int | None = None,
    metadata: Mapping[str, object] | None = None,
    reference: np.ndarray | None = None,
) -> tuple[str, float | None]:
    """Return (verdict label, calibrated probability) for one run.

    With ``metadata`` (recommended) the full three-way decision rules are
    applied, including the INSUFFICIENT_DATA floor and the UNCERTAIN checks;
    without it this falls back to a bare probability threshold for backward
    compatibility with older callers.
    """
    if total_syscalls is None:
        total_syscalls = int(sum(int(v) for v in counts.values()))
    names = feature_names_from_model(model)
    probability = infected_probability(model, counts)
    if metadata is None:
        if threshold is None:
            threshold = DEFAULT_THRESHOLD
        label = "INFECTED" if probability >= threshold else "CLEAN"
        return label, probability
    if threshold is None:
        threshold, _rationale = alert_threshold(metadata)
    decision = decide(
        counts=counts,
        total_syscalls=total_syscalls,
        probability=probability,
        feature_names=names,
        metadata=metadata,
        reference=reference,
        alert_threshold=threshold,
    )
    return decision["verdict"], decision["infected_probability"]


def predict_csv(
    csv_path: Path, artifacts_dir: Path, threshold: float | None, output: Path | None
) -> None:
    """Score a CSV whose columns are raw syscall counts plus an optional label."""
    model, metadata = load_bundle(artifacts_dir)
    reference = load_reference(artifacts_dir)
    resolved, _rationale = (
        (threshold, "--threshold override") if threshold is not None else alert_threshold(metadata)
    )
    names = feature_names_from_model(model)
    handle = output.open("w", newline="", encoding="utf-8") if output else None
    try:
        with csv_path.open(newline="", encoding="utf-8") as source:
            reader = csv.DictReader(source)
            writer = csv.writer(handle) if handle else None
            if writer:
                writer.writerow(
                    ["row", "verdict", "infected_probability", "uncertainty_checks_fired"]
                )
            for index, row in enumerate(reader):
                counts = {name: int(float(row.get(name, 0) or 0)) for name in names}
                total = int(sum(counts.values()))
                decision = decide(
                    counts=counts,
                    total_syscalls=total,
                    probability=infected_probability(model, counts),
                    feature_names=names,
                    metadata=metadata,
                    reference=reference,
                    alert_threshold=resolved,
                )
                verdict = decision["verdict"]
                probability = decision["infected_probability"]
                fired = "|".join(decision["uncertainty_checks_fired"])
                if writer:
                    writer.writerow(
                        [index, verdict, "" if probability is None else f"{probability:.10f}", fired]
                    )
                else:
                    shown = "null" if probability is None else f"{probability:.10f}"
                    print(f"{index},{verdict},{shown},{fired}")
    finally:
        if handle:
            handle.close()


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--artifacts", type=Path, default=Path("artifacts"))
    parser.add_argument(
        "--threshold",
        type=float,
        default=None,
        help="Override the calibrated threshold from model_metadata.json "
        "(default: use the calibration-chosen threshold).",
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    predict_csv(args.csv, args.artifacts, args.threshold, args.out)


if __name__ == "__main__":
    main()
