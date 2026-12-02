
from collections import Counter
from rdkit import Chem


class MarkushValidator:

    # Канонизация молекулярного графа

    @staticmethod
    def canonicalize(smiles):

        mol = Chem.MolFromSmiles(smiles)

        if mol is None or mol.GetNumAtoms() == 0:
            raise ValueError("Invalid SMILES")

        return Chem.MolToSmiles(
            mol,
            canonical=True,
            isomericSmiles=True
        )

    # Обратная сборка молекулы из фрагментов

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

        # Проверяем парность точек присоединения

        labels = Counter(
            atom.GetAtomMapNum()
            for atom in combined.GetAtoms()
            if atom.GetAtomicNum() == 0
        )

        if any(
            label == 0 or count != 2
            for label, count in labels.items()
        ):
            raise ValueError(
                f"Invalid attachment labels: {dict(labels)}"
            )

        # Восстанавливаем химический граф

        mol = Chem.molzip(combined)

        Chem.SanitizeMol(mol)

        # Исключаем незакрытые точки присоединения

        if any(
            atom.GetAtomicNum() == 0
            for atom in mol.GetAtoms()
        ):
            raise ValueError("Unresolved attachment points")

        if len(Chem.GetMolFrags(mol)) != 1:
            raise ValueError("Disconnected reconstructed graph")

        return Chem.MolToSmiles(
            Chem.RemoveHs(mol),
            canonical=True,
            isomericSmiles=True
        )

    # Перечисление разрешённых комбинаций

    def enumerate_model(self, model):

        strategy = model["strategy"]

        combinations = []

        if strategy == "VARIABLE_LINKER":

            for variant in model["allowed_linkers"]:

                combinations.append([
                    model["fragment_a"],
                    variant["linker_smiles"],
                    model["fragment_b"]
                ])

        elif strategy == "MULTI_REGION":

            for variant in model["allowed_combinations"]:

                combinations.append([
                    model["fragment_a"],
                    model["x_variants"][variant["x_id"]],
                    model["fragment_b"],
                    model["r_variants"][variant["r_id"]]
                ])

        elif strategy == "RECURSIVE_MULTI_REGION":

            for variant in model["allowed_combinations"]:

                combinations.append([
                    model["fragment_a"],
                    model["x_variants"][variant["x_id"]],
                    model["fragment_b"],
                    model["y_variants"][variant["y_id"]],
                    model["fragment_c"]
                ])

        else:

            raise ValueError(
                f"Unsupported strategy: {strategy}"
            )

        return combinations

    # Проверка покрытия исходных молекул

    def validate(self, model, original_smiles):

        expected = {
            self.canonicalize(smiles)
            for smiles in original_smiles
        }

        generated = set()
        errors = []

        combinations = self.enumerate_model(model)

        for fragments in combinations:

            try:

                smiles = self.reconstruct(fragments)

                generated.add(smiles)

            except Exception as error:

                errors.append(str(error))

        covered = expected & generated
        missing = expected - generated
        extra = generated - expected

        return {
            "original_molecules": len(expected),
            "generated_molecules": len(generated),
            "covered_molecules": len(covered),
            "missing_molecules": len(missing),
            "extra_molecules": len(extra),

            "coverage_pct": (
                100 * len(covered) / len(expected)
                if expected else 0
            ),

            "exact_set_match": (
                bool(expected)
                and expected == generated
                and not errors
            ),

            "missing_smiles": sorted(missing),
            "extra_smiles": sorted(extra),
            "errors": errors
        }
