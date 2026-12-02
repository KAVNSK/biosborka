
from rdkit import Chem
from rdkit.Chem import rdFMCS


class MCSEngine:

    def __init__(self, timeout=60):

        self.timeout = timeout

    def find(self, smiles_list):

        molecules = [
            Chem.MolFromSmiles(smiles)
            for smiles in smiles_list
        ]

        if len(molecules) < 2:
            raise ValueError(
                "At least two molecules are required"
            )

        if any(mol is None for mol in molecules):
            raise ValueError("Invalid molecular graph")

        # Поиск максимального общего подграфа

        result = rdFMCS.FindMCS(
            molecules,

            threshold=1.0,

            atomCompare=(
                rdFMCS.AtomCompare.CompareElements
            ),

            bondCompare=(
                rdFMCS.BondCompare.CompareOrderExact
            ),

            ringMatchesRingOnly=True,

            completeRingsOnly=True,

            matchChiralTag=False,

            timeout=self.timeout
        )

        core = (
            Chem.MolFromSmarts(result.smartsString)
            if result.smartsString
            else None
        )

        matches = []

        for mol in molecules:

            match = (
                mol.GetSubstructMatch(core)
                if core is not None
                else ()
            )

            matches.append(match)

        matched_count = sum(
            bool(match)
            for match in matches
        )

        heavy_atoms = [
            mol.GetNumHeavyAtoms()
            for mol in molecules
        ]

        core_fractions = [
            len(match) / mol.GetNumHeavyAtoms()
            for mol, match in zip(molecules, matches)
        ]

        return {
            "molecule_count": len(molecules),
            "mcs_smarts": result.smartsString,
            "mcs_atoms": result.numAtoms,
            "mcs_bonds": result.numBonds,
            "timeout_reached": result.canceled,
            "matched_molecules": matched_count,

            "substructure_coverage": (
                matched_count / len(molecules)
            ),

            "mean_core_fraction": (
                sum(core_fractions)
                / len(core_fractions)
            ),

            "min_core_fraction": min(core_fractions),

            "min_molecule_atoms": min(heavy_atoms),

            "max_molecule_atoms": max(heavy_atoms)
        }
