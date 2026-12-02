
from rdkit import Chem
from collections import Counter


class RecursiveFragmentEngine:

    def __init__(self, min_constant_atoms=2):
        self.min_constant_atoms = min_constant_atoms

    def decompose(self, smiles):

        mol = Chem.MolFromSmiles(smiles)

        if mol is None:
            raise ValueError("Invalid SMILES")

        original = Chem.MolToSmiles(
            mol, isomericSmiles=True
        )

        existing_labels = {
            atom.GetAtomMapNum()
            for atom in mol.GetAtoms()
            if atom.GetAtomicNum() == 0
        }

        new_label = max(existing_labels, default=0) + 1

        candidates = []

        for bond in mol.GetBonds():

            # Разрезаем только одинарные связи вне колец

            if (
                bond.IsInRing()
                or bond.GetBondType() != Chem.BondType.SINGLE
                or bond.GetBeginAtom().GetAtomicNum() <= 1
                or bond.GetEndAtom().GetAtomicNum() <= 1
            ):
                continue

            try:

                fragmented = Chem.FragmentOnBonds(
                    mol,
                    [bond.GetIdx()],
                    addDummies=True,
                    dummyLabels=[(999, 999)]
                )

                fragments = Chem.GetMolFrags(
                    fragmented,
                    asMols=True,
                    sanitizeFrags=True
                )

                if len(fragments) != 2:
                    continue

                # Маркируем новую точку присоединения

                for fragment in fragments:

                    for atom in fragment.GetAtoms():

                        if (
                            atom.GetAtomicNum() == 0
                            and atom.GetIsotope() == 999
                        ):

                            atom.SetIsotope(0)
                            atom.SetAtomMapNum(new_label)

                # Проверяем оба направления разложения

                for constant, variable in [
                    fragments,
                    fragments[::-1]
                ]:

                    if (
                        constant.GetNumHeavyAtoms()
                        < self.min_constant_atoms
                    ):
                        continue

                    labels = [
                        atom.GetAtomMapNum()
                        for atom in constant.GetAtoms()
                        if atom.GetAtomicNum() == 0
                    ]

                    # Постоянный концевой фрагмент
                    # не должен содержать прежних точек

                    if labels != [new_label]:
                        continue

                    constant_smiles = Chem.MolToSmiles(
                        constant, isomericSmiles=True
                    )

                    variable_smiles = Chem.MolToSmiles(
                        variable, isomericSmiles=True
                    )

                    combined = Chem.MolFromSmiles(
                        constant_smiles + "." + variable_smiles
                    )

                    reconstructed = Chem.molzip(combined)
                    Chem.SanitizeMol(reconstructed)

                    # Проверка точного восстановления

                    if Chem.MolToSmiles(
                        reconstructed,
                        isomericSmiles=True
                    ) != original:
                        continue

                    candidates.append({
                        "constant_fragment": constant_smiles,
                        "variable_fragment": variable_smiles,
                        "constant_atoms": constant.GetNumHeavyAtoms(),
                        "attachment_label": new_label,
                        "reconstruction_valid": True
                    })

            except Exception:
                continue

        return candidates
