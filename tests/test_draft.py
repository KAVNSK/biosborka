import json
import unittest

from patentbridge.bundle import _procedure_from_rules
from patentbridge.draft import write_draft


BUNDLE = {
    "selected_markush_id": None,
    "scientific_data": {
        "compounds": [{"id": "C1", "original_ids": ["1"]}],
        "syntheses": [],
        "results": [
            {
                "compound_id": "C1",
                "assay_id": "usp1_enzymatic",
                "value": 18.7,
                "unit": "nM",
                "category": "A",
                "availability": "PRESENT",
            }
        ],
    },
    "validation_feedback": [],
    "unresolved_relationships": [],
}
SLOTS = [
    {"slot": "conservative", "status": "ready", "models": []},
    {"slot": "balanced", "status": "module_not_connected", "models": []},
    {"slot": "broad", "status": "module_not_connected", "models": []},
]


class AddsNumber:
    def complete(self, system, user):
        data = json.loads(user)
        data["summary"] += " Добавлено 12345."
        return json.dumps(data, ensure_ascii=False)


class KeepsNumbers:
    def complete(self, system, user):
        data = json.loads(user)
        data["summary"] += " Формулировка без новых чисел."
        return json.dumps(data, ensure_ascii=False)


class DraftTests(unittest.TestCase):
    def test_public_draft_does_not_use_model_numbers_or_disclose_exact_ic50(self):
        draft = write_draft(BUNDLE, "ru", SLOTS, provider=AddsNumber())
        self.assertNotIn("12345", draft["summary"])
        self.assertNotIn("18.7", draft["examples"])

    def test_public_draft_keeps_deterministic_wording(self):
        draft = write_draft(BUNDLE, "ru", SLOTS, provider=KeepsNumbers())
        self.assertNotIn("Формулировка без новых чисел.", draft["summary"])
        self.assertEqual(draft["claims_status"], "BLOCKED")

    def test_broad_formula_stays_in_the_text_and_in_the_drawing(self):
        slots = json.loads(json.dumps(SLOTS))
        slots[2] = {
            "slot": "broad",
            "status": "ready",
            "models": [{"hypothetical": [{"smiles": "CCO", "kind": "HYPOTHETICAL", "class_id": "ethyl"}]}],
        }
        draft = write_draft(BUNDLE, "ru", slots)
        self.assertIn("Широкая формула Маркуша нарисована", draft["detailed_description"])
        self.assertIn("В пункт формулы они не входят", draft["detailed_description"])

        from pathlib import Path
        from docx import Document

        from patentbridge.docx_export import write_docx

        folder = Path(__file__).resolve().parents[1] / "work" / "broad-docx-test"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "application.docx"
        write_docx(path, draft, BUNDLE, slots, folder / "figures")
        texts = [paragraph.text for paragraph in Document(path).paragraphs]
        self.assertTrue(any(text.startswith("Широкая формула Маркуша") for text in texts))
        self.assertTrue((folder / "figures" / "markush_broad_1.png").is_file())

    def test_a_shorter_procedure_that_drops_the_mass_is_rejected(self):
        class Drops:
            def complete(self, system, user):
                return "Синтез без массы. Реакция Сузуки."

        text, source = _procedure_from_rules("LC-MS [M+H]+ 506.2. Выход 40%.", Drops())
        self.assertEqual(source, "source")
        self.assertIn("506.2", text)


if __name__ == "__main__":
    unittest.main()
