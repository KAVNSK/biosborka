"""Run the public stress pack and check the planted conflicts."""

from __future__ import annotations

import importlib.util
import json
import shutil
import unittest
from pathlib import Path

from openpyxl import Workbook

from patentbridge.bundle import load_activity_table
from patentbridge.config import ROOT, Settings
from patentbridge.pipeline import run


def _build():
    path = Path(__file__).resolve().parent / "fixtures" / "build_stress_set.py"
    spec = importlib.util.spec_from_file_location("build_stress_set", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build


class StressPackTests(unittest.TestCase):
    def test_header_can_move_columns(self):
        path = ROOT / "work" / "shifted_activity.xlsx"
        path.parent.mkdir(parents=True, exist_ok=True)
        book = Workbook()
        sheet = book.active
        sheet["A1"] = "Химическая структура"
        sheet["B1"] = "№ соединения"
        sheet["C1"] = "MDA-MB-436 IC50"
        sheet["D1"] = "USP1 IC50"
        sheet["B2"] = 4
        sheet["C2"] = 9
        sheet["D2"] = 3
        book.save(path)
        table = load_activity_table(path)
        self.assertEqual(table[4]["usp1"], 3)
        self.assertEqual(table[4]["cell"], 9)

    def test_public_pack_reports_conflicts_without_crashing(self):
        folder = _build()()
        output = ROOT / "results" / "stress"
        if output.exists():
            shutil.rmtree(output)
        report = run(folder, output, Settings(language="ru", api_key=""))
        bundle = json.loads((output / "bundle.json").read_text(encoding="utf-8"))
        data = bundle["scientific_data"]
        numbers = sorted(int(item["original_ids"][0]) for item in data["compounds"])
        by_id = {item["id"]: item for item in data["results"]}
        unresolved = {item["id"]: item["question"] for item in bundle["unresolved_relationships"]}
        syntheses = {item["compound_id"] for item in data["syntheses"]}

        self.assertEqual(report["status"], "ok", report)
        self.assertEqual(numbers, [1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 13, 14, 15, 16])
        self.assertTrue(all(item["identity"] == "CONFIRMED" for item in data["compounds"]))
        self.assertEqual(by_id["R-usp1_enzymatic-1"]["value"], 25.0)
        self.assertEqual(by_id["R-usp1_enzymatic-1"]["category"], "A")
        self.assertEqual(by_id["R-usp1_enzymatic-3"]["category"], "A")
        self.assertEqual(by_id["R-usp1_enzymatic-4"]["category"], "B")
        self.assertEqual(by_id["R-usp1_enzymatic-5"]["category"], "C")
        self.assertEqual(by_id["R-usp1_enzymatic-6"]["category"], "D")
        self.assertEqual(by_id["R-cell_proliferation-4"]["value"], 1000)
        self.assertEqual(by_id["R-usp1_enzymatic-9"]["value"], 12.5)
        self.assertEqual(by_id["R-usp1_enzymatic-7"]["availability"], "NOT_TESTED")
        self.assertEqual(by_id["R-cell_proliferation-8"]["availability"], "NOT_TESTED")
        self.assertEqual(syntheses, {"C2"})
        self.assertEqual(next(item["smiles"] for item in data["compounds"] if item["id"] == "C2"), "Oc1ccccc1")
        self.assertIn("U-ACT-usp1_enzymatic-1", unresolved)
        self.assertIn("U-SYN-3", unresolved)
        self.assertIn("U-SYN-8", unresolved)
        self.assertIn("U-NOTE-99", unresolved)
        self.assertIn("U-XLS-ROW-11", unresolved)
        self.assertTrue(any(item.startswith("U-NOID-") for item in unresolved))
        self.assertTrue(any(item.startswith("U-DUP-2-") for item in unresolved))
        self.assertIn("U-XLS-cell_proliferation-4", unresolved)
        self.assertIsNone(bundle["selected_markush_id"])
        self.assertIsNone(bundle["markush_handoff"])
        self.assertEqual(report["claims_status"], "BLOCKED")
        self.assertEqual(report["unknown_numbers"], [])
        self.assertEqual(report["validation_errors"], [])
        self.assertEqual(report["markush_slots"]["broad"], "module_not_connected")
        slots = json.loads((output / "markush_slots.json").read_text(encoding="utf-8"))
        balanced = next(item for item in slots if item["slot"] == "balanced")
        kinds = {item["status"] for item in balanced["refusals"]}
        self.assertEqual(balanced["breadth_gain"], 0)
        self.assertIn("singleton", kinds)
        self.assertNotIn("core_too_small", kinds)
        self.assertNotIn("no_valid_markush", kinds)
        narrow = next(item for item in slots if item["slot"] == "conservative")
        covered = set(narrow["models"][0]["covered_compound_ids"])
        self.assertEqual(covered, {"C12", "C13", "C14", "C15", "C16"})
        self.assertEqual(narrow["models"][0]["strategy"], "OBSERVED_RGROUP")
        draft = json.loads((output / "draft.json").read_text(encoding="utf-8"))
        self.assertIn("водород", draft["detailed_description"])
        self.assertIn("хлор", draft["detailed_description"])
        self.assertNotIn("module_not_connected", draft["detailed_description"])
        self.assertNotIn("OBSERVED_RGROUP", draft["detailed_description"])
        self.assertIn("Одиночные структуры", draft["detailed_description"])
        self.assertNotIn("общее ядро слишком мало", draft["detailed_description"])
        self.assertIn("14 соединений", draft["summary"])
        by_compound = {item["id"]: item for item in data["compounds"]}
        self.assertEqual(by_compound["C1"]["original_ids"], ["1"])
        self.assertEqual(by_compound["C12"]["original_ids"], ["12", "10"])
        self.assertIn("Соединение 10 (лабораторный номер 12)", draft["examples"])
        self.assertIn("Гипотеза", draft["scientific_review"])
        findings = json.loads((output / "findings.json").read_text(encoding="utf-8"))
        self.assertFalse(any(item["rule_id"] == "R13" for item in findings))
        self.assertGreaterEqual(report["images"], 1)
        self.assertTrue((output / "application.docx").exists())


if __name__ == "__main__":
    unittest.main()
