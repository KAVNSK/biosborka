"""Run the open PubChem series and check the planted conflicts."""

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
    path = Path(__file__).resolve().parent / "fixtures" / "build_open_series.py"
    spec = importlib.util.spec_from_file_location("build_open_series", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build


class OpenSeriesTests(unittest.TestCase):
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

    def test_open_series_splits_families_and_keeps_conflicts(self):
        folder = _build()()
        output = ROOT / "results" / "open_series"
        if output.exists():
            shutil.rmtree(output)
        report = run(folder, output, Settings(language="ru", api_key=""))
        bundle = json.loads((output / "bundle.json").read_text(encoding="utf-8"))
        data = bundle["scientific_data"]
        numbers = sorted(int(item["original_ids"][0]) for item in data["compounds"])
        by_id = {item["id"]: item for item in data["results"]}
        unresolved = {item["id"] for item in bundle["unresolved_relationships"]}
        syntheses = {item["compound_id"] for item in data["syntheses"]}
        slots = json.loads((output / "markush_slots.json").read_text(encoding="utf-8"))
        narrow = next(item for item in slots if item["slot"] == "conservative")
        covered = {frozenset(model["covered_compound_ids"]) for model in narrow["models"]}

        self.assertEqual(report["status"], "ok", report)
        self.assertEqual(numbers, list(range(1, 11)))
        self.assertEqual(by_id["R-usp1_enzymatic-6"]["value"], 55.0)
        self.assertEqual(syntheses, {"C1"})
        self.assertIn("U-SYN-2", unresolved)
        self.assertIn("U-ACT-usp1_enzymatic-6", unresolved)
        self.assertIn("U-XLS-ROW-11", unresolved)
        self.assertIn("U-NOTE-99", unresolved)
        self.assertEqual(covered, {frozenset({"C1", "C2", "C3"}), frozenset({"C5", "C6", "C7", "C9"})})
        self.assertIsNone(bundle["selected_markush_id"])
        self.assertEqual(report["claims_status"], "BLOCKED")
        self.assertEqual(report["unknown_numbers"], [])
        findings = json.loads((output / "findings.json").read_text(encoding="utf-8"))
        self.assertFalse(any(item["rule_id"] == "R13" for item in findings))
        self.assertGreaterEqual(report["images"], 10)
        self.assertTrue((output / "application.docx").is_file())


if __name__ == "__main__":
    unittest.main()
