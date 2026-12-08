"""Reproduction of the previously copy-pasted preprocessing for equivalence tests.

The original ``predict.py`` and ``train_final_model.py`` were not present in
the repository or the uploaded files.  This module implements the described
old path literally: drop ``unlinkat``, ``np.log1p``, divide each row by its
row sum (0 becomes 1).  It exists only to prove the shared path produces the
same predictions; it is not used by the CLI.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

DROPPED = "unlinkat"


def legacy_matrix(rows: np.ndarray, feature_names: Sequence[str]) -> np.ndarray:
    """Old batch path: a matrix of raw counts in ``feature_names`` order."""
    matrix = np.asarray(rows, dtype=np.float64).copy()
    logged = np.log1p(matrix)
    sums = logged.sum(axis=1, keepdims=True)
    sums[sums == 0] = 1.0
    return logged / sums


def legacy_counts_to_row(counts: dict[str, int], feature_names: Sequence[str]) -> np.ndarray:
    """Old per-row equivalent of the CSV path above."""
    row = np.asarray(
        [counts.get(name, 0) for name in feature_names if name != DROPPED],
        dtype=np.float64,
    ).reshape(1, -1)
    return legacy_matrix(row, [name for name in feature_names if name != DROPPED])
