"""Shared CLEAN / INFECTED / UNCERTAIN / INSUFFICIENT_DATA decision logic.

Used by the CLI (live scan) and by batch prediction, so both paths apply the
exact same rules.  The three uncertainty checks exist because the calibrated
probability alone is overconfident: on the 588-row held-out split, only 5
predictions had a top probability below 0.7.  ``UNCERTAIN`` therefore comes
from checks that are independent of the classifier:

(a) ``total_below_training_min`` — the run made fewer syscalls than the
    smallest run in the training data (14,389); the model is extrapolating.
(b) ``nearest_training_row_too_far`` — the run's cosine similarity to its
    nearest training row (after the shared preprocessing) is below a
    threshold chosen from the training data's own leave-one-out
    nearest-neighbour distribution (5th percentile).
(c) ``unknown_feature_share`` — more than ``unknown_feature_share_threshold``
    (default 5%) of the raw live syscalls are names the model has never seen,
    treating the deliberately excluded ``unlinkat`` as known.  This catches
    scans that execute syscalls the feature space does not contain, e.g.
    unknown numbers mapped to ``syscall_<nr>``.

Verdict precedence:

1. ``total_syscalls < min_syscalls`` (5,000) -> ``INSUFFICIENT_DATA``; no
   probability is reported.
2. Any uncertainty check fired -> ``UNCERTAIN``; the probability is still
   reported, but the verdict is not a yes/no answer.
3. Otherwise -> ``INFECTED`` when probability >= the calibrated alert
   threshold, else ``CLEAN``.

Heimdall is advisory-only: no verdict path ever blocks or changes anything.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np

from heimdall.features import build_feature_row
from heimdall.uncertainty import l2_normalize_rows

CHECK_TOTAL_BELOW_TRAINING_MIN = "total_below_training_min"
CHECK_NEAREST_TOO_FAR = "nearest_training_row_too_far"
CHECK_UNKNOWN_FEATURE_SHARE = "unknown_feature_share"

DEFAULT_MIN_SYSCALLS = 5000
DEFAULT_UNKNOWN_FEATURE_SHARE_THRESHOLD = 0.05
DEFAULT_NN_SIMILARITY_THRESHOLD = 0.0
KNOWN_EXCLUDED_FEATURES = ("unlinkat",)


def unknown_feature_share(
    counts: Mapping[str, int],
    feature_names: list[str],
    known_excluded: tuple[str, ...] = KNOWN_EXCLUDED_FEATURES,
) -> tuple[float, int]:
    """Return (share of live syscalls the model knows nothing about, n_unknown)."""
    known = set(feature_names) | set(known_excluded)
    unknown = sum(int(value) for name, value in counts.items() if name not in known)
    total = sum(int(value) for value in counts.values())
    return (unknown / total if total else 0.0, int(unknown))


def nearest_training_similarity(
    row: np.ndarray, reference: np.ndarray | None
) -> float | None:
    """Cosine similarity of the preprocessed row to its nearest reference row."""
    if reference is None or len(reference) == 0:
        return None
    normed = l2_normalize_rows(np.asarray(reference, dtype=np.float32))
    query = l2_normalize_rows(np.asarray(row, dtype=np.float32))
    return float((query @ normed.T).max())


def decide(
    *,
    counts: Mapping[str, int],
    total_syscalls: int,
    probability: float | None,
    feature_names: list[str],
    metadata: Mapping[str, object],
    reference: np.ndarray | None,
    min_syscalls: int = DEFAULT_MIN_SYSCALLS,
    alert_threshold: float = 0.5,
) -> dict:
    """Apply the decision rules and return every field the verdict needs."""
    if total_syscalls < min_syscalls:
        return {
            "verdict": "INSUFFICIENT_DATA",
            "alert_threshold": float(alert_threshold),
            "infected_probability": None,
            "uncertainty_checks_fired": [],
            "uncertainty_checks_skipped": [],
            "nearest_training_similarity": None,
            "unknown_feature_share": None,
        }

    fired: list[str] = []
    skipped: list[str] = []

    training_min = metadata.get("training_min_total_syscalls")
    if isinstance(training_min, (int, float)) and total_syscalls < int(training_min):
        fired.append(CHECK_TOTAL_BELOW_TRAINING_MIN)

    row = build_feature_row(counts, feature_names)
    similarity = nearest_training_similarity(row, reference)
    nn_threshold = metadata.get(
        "nn_similarity_threshold", DEFAULT_NN_SIMILARITY_THRESHOLD
    )
    if similarity is None:
        skipped.append(CHECK_NEAREST_TOO_FAR)
    elif isinstance(nn_threshold, (int, float)) and similarity < float(nn_threshold):
        fired.append(CHECK_NEAREST_TOO_FAR)

    share, _unknown = unknown_feature_share(
        counts,
        feature_names,
        tuple(metadata.get("known_excluded_features", KNOWN_EXCLUDED_FEATURES)),
    )
    share_threshold = float(
        metadata.get(
            "unknown_feature_share_threshold", DEFAULT_UNKNOWN_FEATURE_SHARE_THRESHOLD
        )
    )
    if share > share_threshold:
        fired.append(CHECK_UNKNOWN_FEATURE_SHARE)

    if fired:
        verdict = "UNCERTAIN"
    elif probability is not None and probability >= float(alert_threshold):
        verdict = "INFECTED"
    else:
        verdict = "CLEAN"

    return {
        "verdict": verdict,
        # caller persists this into the verdict's threshold_used field
        "alert_threshold": float(alert_threshold),
        "infected_probability": probability,
        "uncertainty_checks_fired": fired,
        "uncertainty_checks_skipped": skipped,
        "nearest_training_similarity": similarity,
        "unknown_feature_share": float(share),
    }
