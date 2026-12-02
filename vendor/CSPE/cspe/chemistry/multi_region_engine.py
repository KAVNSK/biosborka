
from itertools import combinations
from collections import Counter
from rdkit import Chem


class MultiRegionEngine:

    def __init__(self, min_constant_atoms=5):

        self.min_constant_atoms = min_constant_atoms

    # Определение точек присоединения

    @staticmethod
    def get_labels(fragment):

        return [
            atom.GetIsotope()
            for atom in fragment.GetAtoms()
            if atom.GetAtomicNum() == 0
        ]

    # Перенумерация точек присоединения

    @staticmethod
    def normalize(fragment, label_map):

        fragment = Chem.Mol(fragment)

        for atom in fragment.GetAtoms():

            if atom.GetAtomicNum() == 0:

                atom.SetAtomMapNum(
                    label_map[atom.GetIsotope()]
                )

                atom.SetIsotope(0)

        return Chem.MolToSmiles(
            fragment,
            canonical=True,
            isomericSmiles=True
        )

    # Точная обратная реконструкция

    @staticmethod
    def reconstruct(fragments):

        params = Chem.SmilesParserParams()
        params.removeHs = False

        combined = Chem.MolFromSmiles(
            ".".join(fragments),
            params
        )

        if combined is None:
            raise ValueError("Invalid fragments")

        labels = Counter(
            atom.GetAtomMapNum()
            for atom in combined.GetAtoms()
            if atom.GetAtomicNum() == 0
        )

        if labels != Counter({1: 2, 2: 2, 3: 2}):
            raise ValueError("Invalid attachment labels")

        reconstructed = Chem.molzip(combined)

        Chem.SanitizeMol(reconstructed)

        if any(
            atom.GetAtomicNum() == 0
            for atom in reconstructed.GetAtoms()
        ):
            raise ValueError("Unresolved attachments")

        return Chem.MolToSmiles(
            Chem.RemoveHs(reconstructed),
            canonical=True,
            isomericSmiles=True
        )

    # Основной алгоритм декомпозиции

    def decompose(self, smiles):

        mol = Chem.MolFromSmiles(smiles)

        if mol is None:
            raise ValueError("Invalid SMILES")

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

        candidates = []

        for cuts in combinations(cuttable_bonds, 3):

            try:

                fragmented = Chem.FragmentOnBonds(
                    mol,
                    list(cuts),
                    addDummies=True,
                    dummyLabels=[
                        (1, 1),
                        (2, 2),
                        (3, 3)
                    ]
                )

                fragments = Chem.GetMolFrags(
                    fragmented,
                    asMols=True,
                    sanitizeFrags=True
                )

                if len(fragments) != 4:
                    continue

                labels = [
                    self.get_labels(fragment)
                    for fragment in fragments
                ]

                # Ищем линейную топологию 1–2–2–1

                if sorted(map(len, labels)) != [1, 1, 2, 2]:
                    continue

                terminals = [
                    i for i in range(4)
                    if len(labels[i]) == 1
                ]

                # Проверяем оба направления цепочки

                for start in terminals:

                    ordered = [start]

                    while len(ordered) < 4:

                        current = ordered[-1]

                        neighbours = [
                            j for j in range(4)
                            if j not in ordered
                            and set(labels[current])
                            & set(labels[j])
                        ]

                        if len(neighbours) != 1:
                            break

                        ordered.append(neighbours[0])

                    if len(ordered) != 4:
                        continue

                    # A–X–B–R

                    a, x, b, r = ordered

                    if min(
                        fragments[a].GetNumHeavyAtoms(),
                        fragments[b].GetNumHeavyAtoms()
                    ) < self.min_constant_atoms:
                        continue

                    # Единая нумерация связей вдоль цепочки

                    label_map = {}

                    for position in range(3):

                        shared = (
                            set(labels[ordered[position]])
                            & set(labels[ordered[position + 1]])
                        )

                        if len(shared) != 1:
                            break

                        old_label = next(iter(shared))

                        label_map[old_label] = position + 1

                    if len(label_map) != 3:
                        continue

                    normalized = [
                        self.normalize(
                            fragments[i],
                            label_map
                        )
                        for i in ordered
                    ]

                    fragment_a, fragment_x, fragment_b, fragment_r = (
                        normalized
                    )

                    core_atoms = (
                        fragments[a].GetNumHeavyAtoms()
                        + fragments[b].GetNumHeavyAtoms()
                    )

                    candidates.append({
                        "core_key": (
                            fragment_a,
                            fragment_b
                        ),
                        "fragment_a": fragment_a,
                        "fragment_x": fragment_x,
                        "fragment_b": fragment_b,
                        "fragment_r": fragment_r,
                        "core_atoms": core_atoms,
                        "core_fraction": (
                            core_atoms / mol.GetNumHeavyAtoms()
                        )
                    })

            except Exception:
                continue

        return candidates
