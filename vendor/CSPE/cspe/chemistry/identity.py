
from rdkit import Chem
from rdkit.Chem import Descriptors
from rdkit.Chem import rdMolDescriptors
from rdkit.Chem.MolStandardize import rdMolStandardize


class ChemicalIdentity:

    def __init__(self):

        # Инициализация таутомерной канонизации
        self.tautomer_enumerator = (
            rdMolStandardize.TautomerEnumerator()
        )

        # Настройки сохранения стереохимии
        self.tautomer_enumerator.SetRemoveSp3Stereo(False)

        self.tautomer_enumerator.SetRemoveBondStereo(False)

        self.tautomer_enumerator.SetReassignStereo(True)

    def analyze(self, smiles):

        # ==================================
        # 1. Проверка химической структуры
        # ==================================

        mol = Chem.MolFromSmiles(smiles)

        if mol is None:

            return {
                "valid": False,
                "error": "Invalid SMILES"
            }

        if mol.GetNumAtoms() == 0:

            return {
                "valid": False,
                "error": "Empty molecule"
            }

        # Проверка неопределённых атомов
        if any(
            atom.GetAtomicNum() == 0
            for atom in mol.GetAtoms()
        ):

            return {
                "valid": False,
                "error": "Contains dummy atoms"
            }

        # ==================================
        # 2. Канонический SMILES
        # ==================================

        canonical_smiles = Chem.MolToSmiles(
            mol,
            canonical=True,
            isomericSmiles=True
        )

        # ==================================
        # 3. SMILES без стереохимии
        # ==================================

        connectivity_mol = Chem.Mol(mol)

        Chem.RemoveStereochemistry(
            connectivity_mol
        )

        connectivity_smiles = Chem.MolToSmiles(
            connectivity_mol,
            canonical=True,
            isomericSmiles=True
        )

        # ==================================
        # 4. Таутомерная канонизация
        # ==================================

        tautomer = (
            self.tautomer_enumerator.Canonicalize(
                Chem.Mol(mol)
            )
        )

        tautomer_smiles = Chem.MolToSmiles(
            tautomer,
            canonical=True,
            isomericSmiles=True
        )

        # ==================================
        # 5. InChI и InChIKey
        # ==================================

        inchi = Chem.MolToInchi(mol)

        inchikey = Chem.MolToInchiKey(mol)

        # ==================================
        # 6. Анализ стереохимии
        # ==================================

        stereo_centers = Chem.FindMolChiralCenters(
            mol,
            includeUnassigned=True,
            useLegacyImplementation=False
        )

        tautomer_stereo_centers = (
            Chem.FindMolChiralCenters(
                tautomer,
                includeUnassigned=True,
                useLegacyImplementation=False
            )
        )

        # ==================================
        # 7. Формирование результата
        # ==================================

        return {

            "valid": True,

            "canonical_smiles":
                canonical_smiles,

            "connectivity_smiles":
                connectivity_smiles,

            "canonical_tautomer_smiles":
                tautomer_smiles,

            "inchi":
                inchi,

            "inchikey":
                inchikey,

            "molecular_formula":
                rdMolDescriptors.CalcMolFormula(mol),

            "molecular_weight":
                Descriptors.MolWt(mol),

            "exact_mass":
                Descriptors.ExactMolWt(mol),

            "heavy_atoms":
                mol.GetNumHeavyAtoms(),

            "formal_charge":
                Chem.GetFormalCharge(mol),

            "stereo_centers":
                stereo_centers,

            "tautomer_stereo_centers":
                tautomer_stereo_centers,

            "assigned_stereo_centers":
                sum(
                    label != "?"
                    for _, label in stereo_centers
                ),

            "unassigned_stereo_centers":
                sum(
                    label == "?"
                    for _, label in stereo_centers
                ),

            "tautomer_changed":
                canonical_smiles != tautomer_smiles

        }
