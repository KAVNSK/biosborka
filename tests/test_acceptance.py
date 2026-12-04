import json
import tempfile
import unittest
from pathlib import Path

from docx import Document

from patentbridge.bundle import apply_markush_choice, discover_inputs, load_activity_table, validate_with_role5
from patentbridge.config import INPUTS_DIR, Settings, default_scheme
from patentbridge.docx_export import heading_texts
from patentbridge.draft import numbers_outside_bundle, write_draft
from patentbridge.pipeline import run
from patentbridge.prior_art import load_cards


ROOT = Path(__file__).resolve().parents[1]


class AcceptanceTests(unittest.TestCase):
    def test_official_fifteen_compounds(self):
        scratch = tempfile.TemporaryDirectory(prefix="patentbridge-acceptance-")
        self.addCleanup(scratch.cleanup)
        output = Path(scratch.name) / "output"
        report = run(INPUTS_DIR, output, Settings(language="ru", api_key=""))
        self.assertEqual(report["status"], "ok", report)
        self.assertEqual(report["compounds"], 15)
        self.assertEqual(report["claims_status"], "BLOCKED")
        self.assertEqual(report["markush_slots"]["balanced"], "ready")
        self.assertEqual(report["unified_markush"]["variants"]["narrow"]["total"], 15)
        self.assertEqual(report["unified_markush"]["variants"]["medium"]["total"], 15)
        self.assertEqual(report["markush_slots"]["broad"], "module_not_connected")
        self.assertEqual(report["ocsr"], "OCSR_NOT_CONFIGURED")
        self.assertEqual(report["images"], 15)
        self.assertEqual(report["unknown_numbers"], [])
        bundle = __import__("json").loads((output / "bundle.json").read_text(encoding="utf-8"))
        compounds = {item["original_ids"][0]: item for item in bundle["scientific_data"]["compounds"]}
        self.assertEqual(len(compounds), 15)
        result = next(
            item
            for item in bundle["scientific_data"]["results"]
            if item["compound_id"] == "C1" and item["assay_id"] == "usp1_enzymatic"
        )
        self.assertEqual(result["value"], 18.7)
        self.assertEqual(result["category"], "A")
        self.assertEqual(result["availability"], "PRESENT")
        missing = next(
            item
            for item in bundle["scientific_data"]["results"]
            if item["compound_id"] == "C13" and item["assay_id"] == "usp1_enzymatic"
        )
        self.assertEqual(missing["availability"], "MISSING")
        table = load_activity_table(discover_inputs(INPUTS_DIR)["xlsx"])
        scheme = default_scheme()
        from build import categorize

        for number in range(1, 16):
            for assay_id, column in (("usp1_enzymatic", "usp1"), ("cell_proliferation", "cell")):
                row = next(
                    item
                    for item in bundle["scientific_data"]["results"]
                    if item["compound_id"] == f"C{number}" and item["assay_id"] == assay_id
                )
                excel = table[number][column]
                if excel is None:
                    self.assertIn(row["availability"], {"MISSING", "NOT_TESTED"})
                    self.assertIsNone(row["value"])
                else:
                    self.assertEqual(row["value"], float(excel))
                    self.assertEqual(row["category"], categorize(float(excel), scheme))
        self.assertTrue(all(item["identity"] == "CONFIRMED" for item in bundle["scientific_data"]["compounds"]))
        images = [item for item in bundle["scientific_data"]["evidence"] if item["id"].startswith("E-IMG-")]
        self.assertEqual(len(images), 15)
        self.assertTrue(all(item["transformation"] == "OCSR_NOT_CONFIGURED" for item in images))
        self.assertIsNone(bundle["markush_handoff"])
        self.assertIsNone(bundle["selected_markush_id"])
        document = Document(str(output / "application.docx"))
        text = "\n".join(p.text for p in document.paragraphs)
        self.assertNotRegex(text, r"IC50\s*[:=]?\s*18[.,]7\s*(?:nM|нМ)")
        self.assertIn("Область техники", text)
        self.assertIn("Уровень техники", text)
        self.assertIn("WO 2023/083285", text)
        draft_file = __import__("json").loads((output / "draft.json").read_text(encoding="utf-8"))
        self.assertNotRegex(draft_file["background"], r"Соединени")
        self.assertTrue(document.tables)
        self.assertTrue(any(len(table.rows) == 16 for table in document.tables))
        self.assertTrue((output / "figures" / "markush_conservative.png").is_file())
        slots = __import__("json").loads((output / "markush_slots.json").read_text(encoding="utf-8"))
        english = write_draft(bundle, "en", slots)
        self.assertEqual(english["language"], "en")
        self.assertEqual(english["claims_status"], "BLOCKED")
        english_text = "\n".join(
            english[key]
            for key in ("technical_field", "background", "summary", "detailed_description", "examples", "claims")
        )
        self.assertEqual(numbers_outside_bundle(english_text, bundle), [])
        from fastapi.testclient import TestClient

        from patentbridge.api import RUNS, app

        RUNS["demo"] = report
        client = TestClient(app)
        self.assertEqual(client.get("/health").status_code, 200)
        self.assertEqual(client.get("/runs/missing").status_code, 404)
        downloaded = client.get("/runs/demo/bundle")
        self.assertEqual(downloaded.status_code, 200)
        self.assertEqual(downloaded.json()["scientific_data"]["compounds"].__len__(), 15)
        self.assertEqual(client.get("/runs/demo/docx").status_code, 200)
        headings = heading_texts(output / "application.docx")
        for title in ("Область техники", "Уровень техники", "Сущность изобретения", "Подробное описание",
                      "Примеры осуществления", "Формула изобретения", "Единая узкая формула Маркуша",
                      "Сводная таблица биологической активности"):
            self.assertIn(title, headings)
        self.assertTrue((output / "scientific_review.docx").is_file())
        findings = json.loads((output / "findings.json").read_text(encoding="utf-8"))
        self.assertTrue(any(item["rule_id"] == "R13" for item in findings))
        self.assertIn("Гипотеза", draft_file["scientific_review"])
        unified = json.loads((output / "unified_narrow.json").read_text(encoding="utf-8"))
        self.assertEqual(len(unified["allowed"]), 15)
        self.assertEqual(len({tuple(row) for row in unified["allowed"].values()}), 15)
        self.assertEqual(compounds["1"]["original_ids"], ["1"])
        chosen = json.loads(json.dumps(bundle))
        cubane = next(
            model
            for model in next(item for item in slots if item["slot"] == "conservative")["models"]
            if set(model["covered_compound_ids"]) == {"C10", "C11", "C15"}
        )
        error = apply_markush_choice(chosen, slots, Settings(approve_markush=True, markush_id=cubane["id"], api_key=""))
        self.assertIsNone(error)
        self.assertEqual(validate_with_role5(chosen), [])
        approved = write_draft(chosen, "ru", slots)
        self.assertEqual(approved["claims_status"], "DRAFT")
        for number in ("10", "11", "15"):
            self.assertIn(number, approved["claims"])
        self.assertNotIn("не сформирован", approved["claims"])
        card_text = [f"{card['patent_id']}, {card['locator']}: {card['quote']}" for card in load_cards()]
        approved_text = "\n".join(
            approved[key]
            for key in ("technical_field", "background", "summary", "detailed_description", "examples", "claims")
        )
        self.assertEqual(numbers_outside_bundle(approved_text, chosen, card_text), [])
        missed = json.loads(json.dumps(bundle))
        self.assertIsNotNone(apply_markush_choice(missed, slots, Settings(markush_id="NO-SUCH", api_key="")))
        self.assertIsNone(missed["selected_markush_id"])


if __name__ == "__main__":
    unittest.main()
