import json
import unittest
from pathlib import Path

from patentbridge.markush_registry import BalancedMarkush, BroadMarkush, build_slots


ROOT = Path(__file__).resolve().parents[1]
CSPE = ROOT / "tests" / "fixtures" / "official_cspe"


class SlotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.molecules = json.loads((CSPE / "molecules.json").read_text(encoding="utf-8"))
        cls.models = json.loads((CSPE / "selected_markush_models.json").read_text(encoding="utf-8"))
        cls.mcs = json.loads((CSPE / "mcs_report.json").read_text(encoding="utf-8"))

    def test_balanced_adds_no_molecules_on_the_cubane_cluster(self):
        slots = build_slots(self.models, self.molecules, self.mcs)
        balanced = next(item for item in slots if item["slot"] == "balanced")
        self.assertEqual(balanced["status"], "ready")
        self.assertEqual(balanced["breadth_gain"], 0)
        model = balanced["models"][0]
        self.assertEqual(model["covered_compound_ids"], ["C15", "C10", "C11"])
        self.assertEqual(model["missing_observed"], [])
        self.assertEqual(model["hypothetical"], [])
        for item in model["hypothetical"]:
            self.assertNotIn("value", item)

    def test_cluster_without_a_narrow_model_is_refused(self):
        report = BalancedMarkush().build(self.models, self.molecules, mcs_report=self.mcs)
        refusal = next(item for item in report["refusals"] if item["cluster_id"] == "CLUSTER_001")
        self.assertEqual(refusal["status"], "core_too_small")
        self.assertEqual(refusal["mcs_atoms"], 12)
        self.assertLess(refusal["mean_core_fraction"], 0.5)
        self.assertAlmostEqual(refusal["mean_core_fraction"], 0.3201298464456359)

    def test_broad_slot_stays_off_without_classes(self):
        slots = build_slots(self.models, self.molecules, self.mcs)
        broad = next(item for item in slots if item["slot"] == "broad")
        self.assertEqual(broad["status"], "module_not_connected")
        self.assertEqual(broad["models"], [])

    def test_broad_slot_rejects_a_substituent_outside_the_class(self):
        balanced = BalancedMarkush().build(self.models, self.molecules, mcs_report=self.mcs)
        path = ROOT / "work" / "classes_reject.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "expansions": [
                        {
                            "id": "not-a-match",
                            "variant_smiles": "CCn1cc([*:4])nc1[*:3]",
                            "class_smarts": "[#8]",
                            "replacement_smiles": ["CCCn1cc([*:4])nc1[*:3]"],
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        report = BroadMarkush().build(balanced, classes_path=path)
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["models"][0]["hypothetical"], [])
        self.assertEqual(report["rejected"][0]["reason"], "source_not_in_class")

    def test_broad_slot_adds_a_class_replacement_without_activity(self):
        balanced = BalancedMarkush().build(self.models, self.molecules, mcs_report=self.mcs)
        path = ROOT / "work" / "classes_ok.json"
        path.write_text(
            json.dumps(
                {
                    "expansions": [
                        {
                            "id": "ethyl-to-propyl",
                            "variant_smiles": "CCn1cc([*:4])nc1[*:3]",
                            "class_smarts": "[#6][#6]",
                            "replacement_smiles": ["CCCn1cc([*:4])nc1[*:3]"],
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        report = BroadMarkush().build(balanced, classes_path=path)
        hypothetical = report["models"][0]["hypothetical"]
        self.assertEqual(len(hypothetical), 1)
        self.assertEqual(hypothetical[0]["kind"], "HYPOTHETICAL")
        self.assertNotIn("value", hypothetical[0])
        self.assertIsNone(report.get("selected_markush_id"))


if __name__ == "__main__":
    unittest.main()
