
from rdkit import Chem, DataStructs
from rdkit.Chem import rdFingerprintGenerator

from cspe.chemistry.identity import ChemicalIdentity


class DualModelValidator:

    def __init__(self):

        self.identity = ChemicalIdentity()

        self.fingerprint_generator = (
            rdFingerprintGenerator.GetMorganGenerator(
                radius=2,
                fpSize=2048,
                includeChirality=True
            )
        )

    # ======================================
    # Анализ отдельного предсказания
    # ======================================

    def analyze_prediction(self, smiles):

        try:

            if not smiles:
                raise ValueError("Empty SMILES")

            result = self.identity.analyze(smiles)

            if not result["valid"]:
                return result

            mol = Chem.MolFromSmiles(
                result["canonical_smiles"]
            )

            # Проверяем потенциальную стереохимию,
            # включая стереохимию двойных связей

            stereo_info = Chem.FindPotentialStereo(mol)

            result["unspecified_stereo"] = sum(

                item.specified
                == Chem.StereoSpecified.Unspecified

                for item in stereo_info

            )

            return result

        except Exception as error:

            return {

                "valid": False,

                "error": str(error)

            }

    # ======================================
    # Расчёт сходства Tanimoto
    # ======================================

    def calculate_similarity(self, smiles_a, smiles_b):

        mol_a = Chem.MolFromSmiles(smiles_a)

        mol_b = Chem.MolFromSmiles(smiles_b)

        if mol_a is None or mol_b is None:
            return None

        fp_a = self.fingerprint_generator.GetFingerprint(
            mol_a
        )

        fp_b = self.fingerprint_generator.GetFingerprint(
            mol_b
        )

        return float(
            DataStructs.TanimotoSimilarity(fp_a, fp_b)
        )

    # ======================================
    # Сравнение двух предсказаний
    # ======================================

    def compare(self, molscribe_smiles, decimer_smiles):

        molscribe = self.analyze_prediction(
            molscribe_smiles
        )

        decimer = self.analyze_prediction(
            decimer_smiles
        )

        result = {

            "molscribe_valid":
                molscribe["valid"],

            "decimer_valid":
                decimer["valid"],

            "canonical_molscribe":
                molscribe.get("canonical_smiles"),

            "canonical_decimer":
                decimer.get("canonical_smiles"),

            "formula_molscribe":
                molscribe.get("molecular_formula"),

            "formula_decimer":
                decimer.get("molecular_formula"),

            "exact_mass_molscribe":
                molscribe.get("exact_mass"),

            "exact_mass_decimer":
                decimer.get("exact_mass"),

            "stereo_molscribe":
                molscribe.get("stereo_centers"),

            "stereo_decimer":
                decimer.get("stereo_centers"),

            "unspecified_molscribe":
                molscribe.get("unspecified_stereo"),

            "unspecified_decimer":
                decimer.get("unspecified_stereo"),

            "tanimoto": None,

            "selected_smiles": None,

            "comparison_status": None,

            "validation_status": "REVIEW_REQUIRED"

        }

        # Обе модели выдали ошибку

        if not molscribe["valid"] and not decimer["valid"]:

            result["comparison_status"] = "BOTH_INVALID"

            result["validation_status"] = "INVALID"

            return result

        # Только одна модель выдала валидный граф

        if not molscribe["valid"] or not decimer["valid"]:

            result["comparison_status"] = "ONE_MODEL_INVALID"

            return result

        # Обе структуры валидны

        result["tanimoto"] = self.calculate_similarity(

            molscribe["canonical_smiles"],

            decimer["canonical_smiles"]

        )

        # Полное совпадение изомерических SMILES

        if (

            molscribe["canonical_smiles"]

            == decimer["canonical_smiles"]

        ):

            unspecified = (

                molscribe["unspecified_stereo"] > 0

                or decimer["unspecified_stereo"] > 0

            )

            result["comparison_status"] = (

                "MATCH_STEREO_UNSPECIFIED"

                if unspecified

                else "EXACT_MATCH"

            )

            result["validation_status"] = "CONSENSUS"

            result["selected_smiles"] = (
                molscribe["canonical_smiles"]
            )

        # Одинаковая связность, различная стереохимия

        elif (

            molscribe["connectivity_smiles"]

            == decimer["connectivity_smiles"]

        ):

            result["comparison_status"] = "STEREO_MISMATCH"

        # Различные молекулярные формулы

        elif (

            molscribe["molecular_formula"]

            != decimer["molecular_formula"]

        ):

            result["comparison_status"] = "FORMULA_MISMATCH"

        # Формулы одинаковые, графы разные

        else:

            result["comparison_status"] = "GRAPH_MISMATCH"

        return result
