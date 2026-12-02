
from itertools import combinations
from rdkit import Chem


class LinkerEngine:

    @staticmethod
    def normalize_fragment(fragment):

        fragment = Chem.Mol(fragment)

        for atom in fragment.GetAtoms():

            if atom.GetAtomicNum() == 0:
                atom.SetIsotope(0)
                atom.SetAtomMapNum(0)

        return Chem.MolToSmiles(
            fragment,
            canonical=True,
            isomericSmiles=True
        )

    def decompose(self, smiles):

        mol = Chem.MolFromSmiles(smiles)

        if mol is None:
            raise ValueError("Invalid SMILES")

        # Рассматриваем одинарные связи вне колец

        cuttable_bonds = [
            bond.GetIdx()
            for bond in mol.GetBonds()
            if (
                bond.GetBondType()
                == Chem.BondType.SINGLE
                and not bond.IsInRing()
                and bond.GetBeginAtom().GetAtomicNum() > 1
                and bond.GetEndAtom().GetAtomicNum() > 1
            )
        ]

        decompositions = []

        for bond_a, bond_b in combinations(
            cuttable_bonds, 2
        ):

            try:

                fragmented = Chem.FragmentOnBonds(
                    mol,
                    [bond_a, bond_b],
                    addDummies=True,
                    dummyLabels=[(1, 1), (2, 2)]
                )

                fragments = Chem.GetMolFrags(
                    fragmented,
                    asMols=True,
                    sanitizeFrags=True
                )

                if len(fragments) != 3:
                    continue

                terminals = []
                linkers = []

                for fragment in fragments:

                    dummies = [
                        atom
                        for atom in fragment.GetAtoms()
                        if atom.GetAtomicNum() == 0
                    ]

                    if len(dummies) == 1:
                        terminals.append(fragment)

                    elif len(dummies) == 2:
                        linkers.append(fragment)

                if len(terminals) != 2:
                    continue

                if len(linkers) != 1:
                    continue

                # Устанавливаем единый порядок
                # концевых фрагментов

                terminals.sort(
                    key=self.normalize_fragment
                )

                fragment_a, fragment_b = terminals
                linker = linkers[0]

                # Исключаем слишком маленькие ядра

                if min(
                    fragment_a.GetNumHeavyAtoms(),
                    fragment_b.GetNumHeavyAtoms()
                ) < 5:
                    continue

                key = (
                    self.normalize_fragment(fragment_a),
                    self.normalize_fragment(fragment_b)
                )

                # Перенумерация точек присоединения

                label_map = {}

                for label, fragment in enumerate(
                    terminals, start=1
                ):

                    for atom in fragment.GetAtoms():

                        if atom.GetAtomicNum() == 0:

                            label_map[
                                atom.GetIsotope()
                            ] = label

                labeled_fragments = []

                for fragment in [
                    fragment_a, fragment_b, linker
                ]:

                    fragment = Chem.Mol(fragment)

                    for atom in fragment.GetAtoms():

                        if atom.GetAtomicNum() == 0:

                            atom.SetAtomMapNum(
                                label_map[atom.GetIsotope()]
                            )

                            atom.SetIsotope(0)

                    labeled_fragments.append(
                        Chem.MolToSmiles(
                            fragment,
                            isomericSmiles=True
                        )
                    )

                # Проверяем обратную реконструкцию

                combined = Chem.MolFromSmiles(
                    ".".join(labeled_fragments)
                )

                reconstructed = Chem.molzip(combined)

                Chem.SanitizeMol(reconstructed)

                original_smiles = Chem.MolToSmiles(
                    mol, isomericSmiles=True
                )

                reconstructed_smiles = Chem.MolToSmiles(
                    reconstructed, isomericSmiles=True
                )

                if original_smiles != reconstructed_smiles:
                    continue

                core_atoms = (
                    fragment_a.GetNumHeavyAtoms()
                    + fragment_b.GetNumHeavyAtoms()
                )

                decompositions.append({
                    "core_key": key,

                    "fragment_a": labeled_fragments[0],

                    "fragment_b": labeled_fragments[1],

                    "linker": labeled_fragments[2],

                    "core_atoms": core_atoms,

                    "core_fraction": (
                        core_atoms / mol.GetNumHeavyAtoms()
                    ),

                    "reconstruction_valid": True
                })

            except Exception:
                continue

        return decompositions
