import copy
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from docx import Document

from patentbridge.bundle import apply_markush_choice
from patentbridge.claims.generator import generate_claim_package, validate_claim_package
from patentbridge.config import Settings
from patentbridge.gap_detector import detect_scientific_gaps
from patentbridge.markush_consolidation import propose_consolidations
from patentbridge.prior_art_audit import audit_prior_art
from patentbridge.sar_analysis import analyze_sar
from patentbridge.synthesis_organizer import organise_syntheses
from patentbridge.prior_art import load_cards
from patentbridge.pipeline import open_formula

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = Path(os.environ.get("PATENTBRIDGE_ACCEPTANCE_OUTPUT", ROOT / "work" / "demo_new32_reviewed"))


def _load(name):
    return json.loads((EXAMPLE / name).read_text(encoding="utf-8"))


class V22Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (EXAMPLE / "bundle.json").is_file():
            raise unittest.SkipTest("Set PATENTBRIDGE_ACCEPTANCE_OUTPUT to a completed expert run")
        cls.bundle = _load("bundle.json")
        cls.slots = _load("markush_slots.json")
        cls.molecules = json.loads((EXAMPLE / "cspe" / "molecules.json").read_text(encoding="utf-8"))

    def test_synthesis_dedup_is_lossless_and_exact(self):
        rows = [
            {"id": "S1", "compound_id": "C1", "procedure": "Стадия 1. Получение A\nК раствору A добавили B (1 г)."},
            {"id": "S2", "compound_id": "C2", "procedure": "Стадия 4. Получение A\nК раствору A добавили B (1 г)."},
            {"id": "S3", "compound_id": "C3", "procedure": "Стадия 1. Получение A\nК раствору A добавили B (2 г)."},
        ]
        result = organise_syntheses(rows)
        self.assertEqual(len(result["common_methods"]), 1)
        self.assertEqual(result["statistics"]["deduplicated_occurrences"], 1)
        self.assertIn("(2 г)", result["per_compound"]["C3"]["stages"][0]["text"])
        self.assertEqual(result["per_compound"]["C2"]["stages"][0]["method_id"], "G01")

    def test_markush_merges_are_exact_and_do_not_mutate_cspe(self):
        before = copy.deepcopy(self.slots)
        report = propose_consolidations(self.slots, self.bundle, self.molecules)
        self.assertEqual(len(report["candidates"]), 2)
        self.assertEqual([x["validation"]["exact_set_match"] for x in report["candidates"]], [True, True])
        self.assertEqual(self.slots, before)
        self.assertFalse(report["core_modified"])
        self.assertFalse(report["claim_eligible"])

    def test_claims_are_candidates_and_not_auto_released(self):
        bundle = copy.deepcopy(self.bundle)
        bundle["selected_markush_id"] = None
        bundle["markush_handoff"] = None
        for model in bundle["scientific_data"]["markush"]:
            model["approval"] = "DRAFT_REQUIRES_EXPERT_REVIEW"
        generated = generate_claim_package(bundle, self.slots, "ru")
        validation = validate_claim_package(bundle, generated, {"abstract": "Тест", "application_title": "USP1"})
        conservative = next(item for item in self.slots if item["slot"] == "conservative")["models"]
        covered = {cid for model in conservative for cid in model.get("covered_compound_ids", [])}
        uncovered = len(self.bundle["scientific_data"]["compounds"]) - len(covered)
        self.assertEqual(len(generated["package"]["claims"]), len(conservative) + len(covered) + uncovered + 2)
        types = [item["type"] for item in generated["package"]["claims"]]
        self.assertEqual(types.count("COMPOUND_GENUS"), len(conservative))
        self.assertEqual(types.count("COMPOUND_SPECIFIC"), len(self.bundle["scientific_data"]["compounds"]))
        self.assertEqual(types.count("COMPOSITION"), 1)
        self.assertEqual(types.count("THERAPEUTIC_USE"), 1)
        self.assertEqual(validation["status"], "BLOCKED")
        self.assertIsNone(validation["regulatory"])
        self.assertFalse(validation["attestation_template"])

    def test_selected_model_generates_dependent_compound_claims_and_proposals(self):
        bundle = copy.deepcopy(self.bundle)
        slots = copy.deepcopy(self.slots)
        error = apply_markush_choice(bundle, slots, Settings(approve_markush=True, markush_id="M-CLUSTER_004", api_key=""))
        self.assertIsNone(error)
        generated = generate_claim_package(bundle, slots, "ru")
        types = [x["type"] for x in generated["package"]["claims"]]
        self.assertEqual(types.count("COMPOUND_GENUS"), 1)
        self.assertGreaterEqual(types.count("COMPOUND_SPECIFIC"), 1)
        self.assertEqual(types.count("COMPOSITION"), 1)
        self.assertEqual(types.count("THERAPEUTIC_USE"), 1)
        self.assertIn("общей формулы 4", generated["candidate_texts"][0]["text"])
        self.assertTrue(all(x["mode"] == "EXTERNAL" for x in generated["package"]["models"]))
        validation = validate_claim_package(bundle, generated, {"abstract": "Тест", "application_title": "USP1"})
        self.assertEqual(validation["status"], "REVIEW_REQUIRED")

    def test_gap_detector_flags_real_review_items_without_false_missing_relation_flags(self):
        report = detect_scientific_gaps(self.bundle)
        codes = {x["rule_id"] for x in report["findings"]}
        self.assertIn("CELL_CULTURE_CONDITION_REVIEW", codes)
        self.assertIn("SYNTHESIS_NOT_DOCUMENTED", codes)
        self.assertNotIn("RESULT_RELATION_INVALID", codes)
        self.assertEqual(report["counts"]["BLOCK"], 0)

    def test_sar_is_descriptive_and_has_paired_data(self):
        report = analyze_sar(self.bundle)
        self.assertEqual(report["paired_assay_correlation"]["n_paired_compounds"], 26)
        self.assertIsNotNone(report["paired_assay_correlation"]["rho"])
        self.assertEqual(report["scope"], "INTERNAL_EXPLORATORY_ONLY")
        self.assertIn("does not establish", report["paired_assay_correlation"]["interpretation"])

    def test_markush_selection_is_not_approval(self):
        bundle = copy.deepcopy(self.bundle)
        slots = copy.deepcopy(self.slots)
        error = apply_markush_choice(bundle, slots, Settings(markush_id="M-CLUSTER_004", approve_markush=False, api_key=""))
        self.assertIsNone(error)
        self.assertEqual(bundle["selected_markush_id"], "M-CLUSTER_004")
        self.assertIsNone(bundle["markush_handoff"])
        record = next(x for x in bundle["scientific_data"]["markush"] if x["id"] == "M-CLUSTER_004")
        self.assertNotEqual(record["approval"], "APPROVED")

    def test_chemistry_names_distinguish_ring_heteroatoms_and_isotopes(self):
        from patentbridge.chemistry_naming import describe_fragment
        fluoro_phenyl = describe_fragment("Fc1cc([*:2])ccc1[*:1]", "X1")
        pyridyl = describe_fragment("c1cc([*:2])ncc1[*:1]", "X2")
        deuteromethyl = describe_fragment("[2H]C([2H])([2H])[*:3]", "R2")
        self.assertEqual(fluoro_phenyl["ring_class"], "aromatic_carbocyclic")
        self.assertEqual(pyridyl["ring_class"], "heteroaromatic")
        self.assertEqual(deuteromethyl["formula"], "CD3*")
        self.assertEqual(deuteromethyl["isotopes"][0]["mass_number"], 2)

    def test_prior_art_audit_does_not_claim_novelty(self):
        report = audit_prior_art(load_cards(), self.bundle)
        self.assertEqual(report["novelty_and_inventive_step"], "NOT_ASSESSED")
        self.assertEqual(report["search_plan"]["execution_status"], "NOT_EXECUTED")

    def test_open_formula_builds_selected_claims_but_keeps_review_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "run"
            shutil.copytree(EXAMPLE, target)
            result = open_formula(target, "M-CLUSTER_004")
            bundle = json.loads((target / "bundle.json").read_text(encoding="utf-8"))
            claims = json.loads((target / "claims_sidecar.json").read_text(encoding="utf-8"))
            validation = json.loads((target / "claims_validation.json").read_text(encoding="utf-8"))
            self.assertEqual(bundle["selected_markush_id"], "M-CLUSTER_004")
            self.assertEqual(result["claims_status"], "REVIEW_REQUIRED")
            self.assertIsNone(bundle["markush_handoff"])
            selected_record = next(x for x in bundle["scientific_data"]["markush"] if x["id"] == "M-CLUSTER_004")
            self.assertNotEqual(selected_record["approval"], "APPROVED")
            self.assertEqual(sum(x["type"] == "COMPOUND_GENUS" for x in claims["claims"]), 1)
            self.assertFalse(validation["regulatory"]["export_ready"])

    def test_public_docx_redaction_and_format(self):
        path = EXAMPLE / "application.docx"
        doc = Document(str(path))
        text = "\n".join([p.text for p in doc.paragraphs] + [c.text for t in doc.tables for row in t.rows for c in row.cells])
        self.assertNotRegex(text, re.compile(r"\bISM\d+\b", re.I))
        self.assertNotRegex(text, re.compile(r"IC50\s*(?:[:=]\s*)?\d+(?:[.,]\d+)?\s*(?:nM|нМ|µM|мкМ)", re.I))
        section = doc.sections[0]
        self.assertAlmostEqual(section.page_width.mm, 210, delta=0.5)
        self.assertAlmostEqual(section.left_margin.mm, 25, delta=0.5)
        self.assertEqual(doc.styles["Normal"].font.name, "Times New Roman")


if __name__ == "__main__":
    unittest.main()
