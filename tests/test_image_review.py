import json
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from patentbridge.api import app
from patentbridge.images import canonical_structure

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ROOT / "inputs"
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
)


class MatrixTests(unittest.TestCase):
    def test_the_organizer_bundle_fills_the_matrix_and_the_detector(self):
        from patentbridge.page import _evidence_matrix, _gap_rows, _structure_cards

        folder = ROOT / "work" / "organizer_full"
        bundle = json.loads((folder / "bundle.json").read_text(encoding="utf-8"))
        findings = json.loads((folder / "findings.json").read_text(encoding="utf-8"))
        matrix = _evidence_matrix(bundle)
        self.assertEqual(len(matrix), 15)
        cards = _structure_cards(bundle, "organizer")
        self.assertEqual(cards[0]["formula"][:1], "C")
        self.assertEqual(cards[0]["enzyme_category"], "A")
        self.assertEqual(cards[0]["cell_category"], "B")
        self.assertEqual(matrix[0]["enzyme"], "18.7 нМ")
        self.assertEqual(matrix[0]["cell"], "214 нМ")
        row_13 = next(item for item in matrix if item["number"] == "13")
        self.assertEqual(row_13["synthesis"], "нет")
        self.assertEqual(row_13["enzyme"], "нет")
        detector = _gap_rows(findings, bundle.get("unresolved_relationships") or [])
        self.assertTrue(any(item["rule"] == "R02" and item["recommendation"] for item in detector))


class SectionTests(unittest.TestCase):
    def test_examples_are_the_compounds_outside_every_formula(self):
        from patentbridge.page import _example_sentence

        compounds = [
            {"id": "C1", "original_ids": ["1"]},
            {"id": "C12", "original_ids": ["12"]},
        ]
        models = [{"covered_compound_ids": ["C1"]}]
        self.assertIn("12", _example_sentence(compounds, models))
        self.assertNotIn("Соединение 1 осталось", _example_sentence(compounds, models))


class ImageReviewTests(unittest.TestCase):
    def test_only_a_real_molecule_is_accepted(self):
        self.assertEqual(canonical_structure("c1ccccc1"), "c1ccccc1")
        with self.assertRaises(ValueError):
            canonical_structure("[*:1]C")
        with self.assertRaises(ValueError):
            canonical_structure("C.C")
        with self.assertRaises(ValueError):
            canonical_structure("not a structure")

    def test_the_page_asks_for_a_checked_smiles(self):
        html = TestClient(app).get("/").text
        self.assertIn("Принять структуру", html)
        self.assertIn("только картинка", html)

    def test_an_image_without_a_graph_waits_for_the_user(self):
        run_id = "abc123abc123"
        output = ROOT / "work" / "gui" / run_id / "output"
        picture = output / "structure_images" / "only.png"
        if output.exists():
            import shutil

            shutil.rmtree(output.parent)
        picture.parent.mkdir(parents=True)
        picture.write_bytes(PNG)
        (output / "cspe").mkdir()
        (output / "cspe" / "molecules.json").write_text(
            json.dumps(
                [
                    {
                        "valid": True,
                        "canonical_smiles": "c1ccccc1",
                        "exact_mass": 78.046950192,
                        "molecule_id": "MOL_0001",
                        "sources": [
                            {
                                "source_format": "sdf",
                                "metadata": {"original_properties": {"Compound_No": "1"}},
                            }
                        ],
                    }
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (output / "image_records.json").write_text(
            json.dumps(
                [
                    {
                        "compound_number": 2,
                        "path": str(picture),
                        "recognition": "INVALID",
                        "unresolved": True,
                        "model_smiles": "C1C",
                        "model_smiles_alt": "",
                    }
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (output / "run_inputs.json").write_text(
            json.dumps(
                {
                    "sdf": str(next(INPUTS.glob("*.sdf"))),
                    "xlsx": str(next(INPUTS.glob("*.xlsx"))),
                    "bio": str(next(path for path in INPUTS.glob("*.docx") if "иолог" in path.name)),
                    "synth": str(next(path for path in INPUTS.glob("*.docx") if "интет" in path.name)),
                    "language": "ru",
                    "scheme_path": None,
                    "classes_path": None,
                    "technical_problem": "",
                    "technical_result": "",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (output / "run_report.json").write_text("{}", encoding="utf-8")
        client = TestClient(app)
        kept = client.post(f"/ui/runs/{run_id}/image", json={"number": 1, "smiles": "c1ccccc1"})
        self.assertEqual(kept.status_code, 400, kept.text)
        self.assertIn("граф", kept.json()["detail"])
        broken = client.post(f"/ui/runs/{run_id}/image", json={"number": 2, "smiles": "C1C"})
        self.assertEqual(broken.status_code, 400, broken.text)
        accepted = client.post(f"/ui/runs/{run_id}/image", json={"number": 2, "smiles": "Cc1ccccc1"})
        self.assertEqual(accepted.status_code, 200, accepted.text)
        view = accepted.json()["view"]
        self.assertEqual(view["compounds"], 2)
        self.assertEqual(view["image_reviews"], [])
        self.assertEqual(view["claims"], "закрыт")
        bundle = json.loads((output / "bundle.json").read_text(encoding="utf-8"))
        user = next(item for item in bundle["scientific_data"]["compounds"] if item["id"] == "C2")
        self.assertEqual(user["smiles"], "Cc1ccccc1")
        self.assertTrue(any(item["id"] == "USER" for item in bundle["scientific_data"]["sources"]))
