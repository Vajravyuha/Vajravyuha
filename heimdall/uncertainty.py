"""Shared math for the nearest-training-row uncertainty check.

Used in two places:

* ``heimdall.train`` — after fitting, the L2-normalised training matrix is
  stored as ``artifacts/train_reference.npz`` and the leave-one-out (LOO)
  nearest-neighbour distribution of that same matrix is summarised so a
  similarity threshold can be chosen from the training data itself;
* ``heimdall.predict`` — at scan time the live row is compared against the
  stored reference matrix.

Rows are the shared preprocessed rows (log1p -> divide by row sum) from
:mod:`heimdall.features`, L2-normalised so a dot product is cosine similarity.
"""

from __future__ import annotations

import numpy as np

LOO_PERCENTILE = 5.0  # a live row is "atypical" if it is farther from its
# nearest neighbour than 95% of training rows are from theirs


def l2_normalize_rows(matrix: np.ndarray) -> np.ndarray:
    """Return rows scaled to unit L2 norm (zero rows stay zero)."""
    matrix = np.asarray(matrix, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0.0] = 1.0
    return (matrix / norms).astype(np.float32)


def max_cosine_similarity(query: np.ndarray, reference: np.ndarray) -> float:
    """Cosine similarity of one preprocessed row to its nearest reference row."""
    query = np.asarray(query, dtype=np.float32).reshape(1, -1)
    ref = l2_normalize_rows(reference)
    q = l2_normalize_rows(query)
    return float((q @ ref.T).max())


def nearest_neighbor_matrix(matrix: np.ndarray, *, block_size: int = 512) -> np.ndarray:
    """Return, for each row, the cosine similarity to its nearest *other* row.

    The matrix is small (a few thousand x a few hundred) but the pairwise
    product is computed in blocks to keep memory predictable.  The diagonal
    is excluded, which is exactly the leave-one-out distribution used to
    pick the scan-time threshold.
    """
    normed = l2_normalize_rows(matrix)
    n_rows = normed.shape[0]
    best = np.full(n_rows, -1.0, dtype=np.float64)
    for start in range(0, n_rows, block_size):
        stop = min(start + block_size, n_rows)
        sims = normed[start:stop] @ normed.T  # (block, n_rows)
        rows = np.arange(start, stop)
        sims[np.arange(stop - start), rows] = -1.0  # exclude self
        best[start:stop] = sims.max(axis=1)
    return best


def loo_similarity_summary(matrix: np.ndarray) -> dict[str, float]:
    """Summarise the leave-one-out nearest-neighbour distribution."""
    sims = nearest_neighbor_matrix(matrix)
    return {
        "min": float(sims.min()),
        "p1": float(np.percentile(sims, 1)),
        "p5": float(np.percentile(sims, LOO_PERCENTILE)),
        "p25": float(np.percentile(sims, 25)),
        "p50": float(np.percentile(sims, 50)),
        "max": float(sims.max()),
        "n_rows": int(sims.shape[0]),
        "percentile_used": LOO_PERCENTILE,
    }


def similarity_threshold_from_loo(summary: dict[str, float]) -> float:
    """Pick the scan-time threshold: the LOO percentile recorded in the summary."""
    key = f"p{int(summary['percentile_used'])}"
    return float(summary[key])
