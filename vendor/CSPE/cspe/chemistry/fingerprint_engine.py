
from rdkit import Chem
from rdkit import DataStructs
from rdkit.Chem import rdFingerprintGenerator

import numpy as np


class FingerprintEngine:

    def __init__(
        self,
        radius=2,
        fp_size=2048,
        include_chirality=False
    ):

        self.radius = radius
        self.fp_size = fp_size
        self.include_chirality = include_chirality

        self.generator = (
            rdFingerprintGenerator.GetMorganGenerator(
                radius=radius,
                fpSize=fp_size,
                includeChirality=include_chirality
            )
        )

    # Генерация fingerprint одной молекулы

    def generate(self, smiles):

        mol = Chem.MolFromSmiles(smiles)

        if mol is None or mol.GetNumAtoms() == 0:
            raise ValueError(f"Invalid SMILES: {smiles}")

        return self.generator.GetFingerprint(mol)

    # Генерация fingerprints набора молекул

    def generate_batch(self, smiles_list):

        return [
            self.generate(smiles)
            for smiles in smiles_list
        ]

    # Преобразование в числовую матрицу

    def to_numpy(self, fingerprints):

        matrix = np.zeros(
            (len(fingerprints), self.fp_size),
            dtype=np.uint8
        )

        for i, fingerprint in enumerate(fingerprints):

            DataStructs.ConvertToNumpyArray(
                fingerprint,
                matrix[i]
            )

        return matrix
