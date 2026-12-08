"""The single shared preprocessing path for Heimdall training and serving.

One row is one whole program run.  The transformation is deliberately simple:

1. discard ``unlinkat`` (it is present in the training CSV but is not a model feature);
2. replace every raw syscall count ``c`` with ``log1p(c)``;
3. divide the whole row by its own sum (a zero sum is replaced by 1).

Training and live scanning both call :func:`build_feature_row`, so the two
paths cannot drift apart.  Missing syscalls are treated as a count of zero.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np

DROPPED_SYSCALL = "unlinkat"
LABEL_COLUMN = "label"


def drop_unlinkat(counts: Mapping[str, int]) -> dict[str, int]:
    """Return a copy of ``counts`` without the excluded ``unlinkat`` entry."""
    return {name: int(value) for name, value in counts.items() if name != DROPPED_SYSCALL}


def feature_names_from_csv(header: Sequence[str]) -> list[str]:
    """Return the fixed feature order taken from a training CSV header.

    The label column and ``unlinkat`` are removed; every other column keeps
    its original order.  The saved model's ``feature_names_in_`` must match.
    """
    return [
        name
        for name in header
        if name != LABEL_COLUMN and name != DROPPED_SYSCALL
    ]


def feature_names_from_model(model: object) -> list[str]:
    """Return the model's own feature order, checking the drop was applied."""
    names = list(getattr(model, "feature_names_in_"))
    if DROPPED_SYSCALL in names:
        raise ValueError(
            "Model still contains 'unlinkat'; train with heimdall.features "
            "so training and serving use the same columns."
        )
    return names


def build_feature_row(
    counts: Mapping[str, int], feature_names: Sequence[str]
) -> np.ndarray:
    """Turn ``{syscall_name: count}`` into one model-ready float row.

    Args:
        counts: raw counts for one complete program run.  Names that are not
            in ``feature_names`` (including ``unlinkat``) are ignored.
        feature_names: exact model feature order, normally
            ``model.feature_names_in_``.

    Returns:
        A numpy array of shape ``(1, len(feature_names))``.
    """
    clean = drop_unlinkat(counts)
    for name, value in clean.items():
        if value < 0:
            raise ValueError(f"Negative syscall count for {name!r}: {value}")

    values = np.fromiter(
        (clean.get(name, 0) for name in feature_names),
        dtype=np.float64,
        count=len(feature_names),
    ).reshape(1, -1)

    logged = np.log1p(values)
    row_sum = float(logged.sum())
    if row_sum == 0.0:
        row_sum = 1.0
    return logged / row_sum
