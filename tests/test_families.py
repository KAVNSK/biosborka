import json
import unittest
from pathlib import Path

from patentbridge.families import refine_families

ROOT = Path(__file__).resolve().parents[1]
MOLECULES = ROOT / "tests" / "fixtures" / "official_cspe" / "molecules.json"


def _numbers(model, molecules):
    by_id = {item["molecule_id"]: item for item in molecules}
    found = []
    for molecule_id in model.get("source_molecules") or []:
        molecule = by_id[molecule_id]
        for source in molecule.get("sources") or []:
            raw = ((source.get("metadata") or {}).get("original_properties") or {}).get("Compound_No")
            if raw is not None:
                found.append(int(raw))
                break
    return sorted(found)


class FamilyTests(unittest.TestCase):
    def test_official_series_splits_into_three_formulas_and_one_example(self):
        molecules = json.loads(MOLECULES.read_text(encoding="utf-8"))
        refined = refine_families(molecules)
        groups = [_numbers(model, molecules) for model in refined["models"]]
        self.assertIn([1, 2, 3, 4, 5, 6, 7, 8, 9], groups)
        self.assertIn([10, 11, 15], groups)
        self.assertIn([13, 14], groups)
        singletons = [
            item["molecule_ids"]
            for item in refined["clusters"]
            if item["status"] == "SINGLETON_NO_MARKUSH"
        ]
        self.assertEqual(len(singletons), 1)
        only = singletons[0][0]
        number = next(
            int(source["metadata"]["original_properties"]["Compound_No"])
            for molecule in molecules
            if molecule["molecule_id"] == only
            for source in molecule["sources"]
        )
        self.assertEqual(number, 12)


if __name__ == "__main__":
    unittest.main()
