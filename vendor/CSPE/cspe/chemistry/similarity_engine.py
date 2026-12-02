
import numpy as np
from rdkit import DataStructs


class SimilarityEngine:

    # Сходство двух молекулярных fingerprints

    def compare(self, fingerprint_a, fingerprint_b):

        return float(
            DataStructs.TanimotoSimilarity(
                fingerprint_a,
                fingerprint_b
            )
        )

    # Попарная матрица сходства

    def similarity_matrix(self, fingerprints):

        n = len(fingerprints)

        matrix = np.eye(n, dtype=float)

        for i in range(1, n):

            similarities = (
                DataStructs.BulkTanimotoSimilarity(
                    fingerprints[i],
                    fingerprints[:i]
                )
            )

            matrix[i, :i] = similarities
            matrix[:i, i] = similarities

        return matrix

    # Преобразование сходства в расстояние

    def distance_matrix(self, fingerprints):

        return 1.0 - self.similarity_matrix(
            fingerprints
        )
