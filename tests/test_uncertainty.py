"""Tests for heimdall.uncertainty similarity helpers."""

import unittest

import numpy as np

from heimdall.uncertainty import (
    l2_normalize_rows,
    loo_similarity_summary,
    max_cosine_similarity,
    nearest_neighbor_matrix,
    similarity_threshold_from_loo,
)


class NormalizeTests(unittest.TestCase):
    def test_unit_norms(self):
        matrix = np.array([[3.0, 4.0], [0.0, 0.0]], dtype=np.float32)
        normed = l2_normalize_rows(matrix)
        np.testing.assert_allclose(np.linalg.norm(normed[0]), 1.0, atol=1e-6)
        np.testing.assert_allclose(normed[1], np.zeros(2, dtype=np.float32))


class SimilarityTests(unittest.TestCase):
    def test_identical_rows_score_one(self):
        reference = np.array([[0.5, 0.5, 0.0]], dtype=np.float32)
        query = np.array([[0.5, 0.5, 0.0]], dtype=np.float32)
        self.assertAlmostEqual(max_cosine_similarity(query, reference), 1.0, places=6)

    def test_orthogonal_rows_score_zero(self):
        reference = np.array([[1.0, 0.0]], dtype=np.float32)
        query = np.array([[0.0, 1.0]], dtype=np.float32)
        self.assertAlmostEqual(max_cosine_similarity(query, reference), 0.0, places=6)

    def test_nearest_neighbor_excludes_self_but_keeps_duplicates(self):
        matrix = np.array(
            [
                [0.8, 0.2, 0.0, 0.0],
                [0.0, 0.0, 0.7, 0.3],
                [0.8, 0.2, 0.0, 0.0],  # duplicate of row 0
                [0.1, 0.1, 0.6, 0.2],
            ],
            dtype=np.float32,
        )
        sims = nearest_neighbor_matrix(matrix)
        self.assertAlmostEqual(sims[0], 1.0, places=6)  # finds its duplicate, not itself
        self.assertAlmostEqual(sims[2], 1.0, places=6)
        self.assertLess(sims[1], 1.0)

    def test_loo_summary_and_threshold(self):
        rng = np.random.default_rng(42)
        matrix = rng.random((50, 8), dtype=np.float32) + 0.01
        summary = loo_similarity_summary(matrix)
        for key in ("min", "p1", "p5", "p25", "p50", "max"):
            self.assertIn(key, summary)
        threshold = similarity_threshold_from_loo(summary)
        self.assertAlmostEqual(threshold, summary["p5"])


if __name__ == "__main__":
    unittest.main()
