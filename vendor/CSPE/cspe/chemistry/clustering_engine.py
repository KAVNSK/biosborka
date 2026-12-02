
import numpy as np
from rdkit.ML.Cluster import Butina


class ClusteringEngine:

    def cluster(
        self,
        similarity_matrix,
        similarity_threshold=0.5
    ):

        matrix = np.asarray(
            similarity_matrix,
            dtype=float
        )

        n = len(matrix)

        # Проверяем входную матрицу

        if n == 0:
            return []

        if matrix.shape != (n, n):
            raise ValueError("Invalid matrix shape")

        if not np.allclose(matrix, matrix.T):
            raise ValueError("Matrix is not symmetric")

        if not 0 <= similarity_threshold <= 1:
            raise ValueError("Invalid threshold")

        # Преобразуем сходство в расстояние

        distances = []

        for i in range(1, n):

            for j in range(i):

                distances.append(
                    1.0 - matrix[i, j]
                )

        distance_threshold = (
            1.0 - similarity_threshold
        )

        # Кластеризация Butina

        clusters = Butina.ClusterData(

            distances,

            nPts=n,

            distThresh=distance_threshold,

            isDistData=True,

            reordering=True

        )

        return clusters
