
from rdkit import Chem
from rdkit.Chem import rdRGroupDecomposition


class RGroupEngine:

    def decompose(self, core_smarts, smiles_list):

        core = Chem.MolFromSmarts(core_smarts)

        if core is None or core.GetNumAtoms() == 0:
            raise ValueError("Invalid core SMARTS")

        molecules = [
            Chem.MolFromSmiles(smiles)
            for smiles in smiles_list
        ]

        if any(mol is None for mol in molecules):
            raise ValueError("Invalid molecular graph")

        # Настройки R-group decomposition

        params = (
            rdRGroupDecomposition
            .RGroupDecompositionParameters()
        )

        params.onlyMatchAtRGroups = False

        params.removeAllHydrogenRGroups = True

        params.removeAllHydrogenRGroupsAndLabels = True

        params.removeHydrogensPostMatch = True

        # Разрешаем дополнительные точки присоединения

        params.allowMultipleRGroupsOnUnlabelled = True

        # Метки точек присоединения — atom map

        params.rgroupLabelling = (
            rdRGroupDecomposition.RGroupLabelling.AtomMap
        )

        # Выполняем декомпозицию

        rows, unmatched = (
            rdRGroupDecomposition.RGroupDecompose(
                [core],
                molecules,
                asSmiles=True,
                asRows=True,
                options=params
            )
        )

        unmatched = list(unmatched)

        matched_indices = [
            i for i in range(len(molecules))
            if i not in unmatched
        ]

        assert len(rows) == len(matched_indices)

        return {
            "rows": rows,
            "matched_indices": matched_indices,
            "unmatched_indices": unmatched,
            "matched_count": len(matched_indices),
            "total_molecules": len(molecules)
        }
