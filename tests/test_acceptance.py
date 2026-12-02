import shutil
import unittest
from pathlib import Path

from docx import Document

from patentbridge.bundle import discover_inputs, load_activity_table
from patentbridge.config import INPUTS_DIR, Settings, default_scheme
from patentbridge.draft import numbers_outside_bundle, write_draft
from patentbridge.pipeline import run


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "work" / "accept_run"


class AcceptanceTests(unittest.TestCase):
    def test_official_fifteen_compounds(self):
        if OUTPUT.exists():
            shutil.rmtree(OUTPUT)
        report = run(INPUTS_DIR, OUTPUT, Settings(language="ru", api_key=""))
        self.assertEqual(report["status"], "ok", report)
        self.assertEqual(report["compounds"], 15)
        self.assertEqual(report["claims_status"], "BLOCKED")
        self.assertEqual(report["markush_slots"]["balanced"], "ready")
        self.assertEqual(report["balanced_breadth_gain"], 0)
        self.assertEqual(report["markush_slots"]["broad"], "module_not_connected")
        self.assertEqual(report["ocsr"], "OCSR_NOT_CONFIGURED")
        self.assertEqual(report["images"], 15)
        self.assertEqual(report["unknown_numbers"], [])
        bundle = __import__("json").loads((OUTPUT / "bundle.json").read_text(encoding="utf-8"))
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
        self.assertEqual(missing["availability"], "NOT_TESTED")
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
                    self.assertEqual(row["availability"], "NOT_TESTED")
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
        document = Document(str(OUTPUT / "application.docx"))
        text = "\n".join(p.text for p in document.paragraphs)
        self.assertIn("18.7", text)
        self.assertIn("Область техники", text)
        self.assertIn("Уровень техники", text)
        self.assertIn("WO 2023/083285", text)
        draft_file = __import__("json").loads((OUTPUT / "draft.json").read_text(encoding="utf-8"))
        self.assertNotRegex(draft_file["background"], r"Соединени")
        self.assertTrue(document.tables)
        self.assertEqual(len(document.tables[0].rows), 16)
        self.assertTrue((OUTPUT / "figures" / "markush_conservative.png").is_file())
        slots = __import__("json").loads((OUTPUT / "markush_slots.json").read_text(encoding="utf-8"))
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


if __name__ == "__main__":
    unittest.main()
