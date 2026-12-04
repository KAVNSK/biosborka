import os
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from patentbridge.api import app
from patentbridge.markush_registry import check_class_rows
from patentbridge.page import scheme_from_thresholds, store_key

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ROOT / "inputs"


class PageTests(unittest.TestCase):
    def test_the_instruction_is_under_the_button(self):
        html = TestClient(app).get("/").text
        self.assertLess(html.index(">Собрать<"), html.index('id="help"'))
        self.assertIn("Структуры, SDF", html)
        self.assertIn("Единая формула Маркуша", html)
        self.assertIn("Матрица свидетельств", html)
        self.assertIn("Детектор пробелов", html)
        self.assertIn('id="export-screen"', html)
        self.assertNotIn('name="markush_id"', html)
        self.assertNotIn("approve_image", html)
        key = TestClient(app).get("/ui/key").json()
        self.assertEqual(set(key), {"saved"})

    def test_thresholds_must_increase(self):
        with self.assertRaises(ValueError):
            scheme_from_thresholds(1000, 50, 10)

    def test_a_bad_class_is_refused_before_chemistry(self):
        message = check_class_rows([{"variant_smiles": "CO[*:1]", "class_smarts": "not-a-smarts", "replacement_smiles": ["C[*:1]"]}])
        self.assertIn("RDKit", message)
        response = TestClient(app).post(
            "/ui/runs",
            files=_files(),
            data={"class_variant": "CO[*:1]", "class_smarts": "not-a-smarts", "class_replacement": "C[*:1]"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("RDKit", response.json()["detail"])

    def test_a_saved_key_stays_out_of_the_answer(self):
        folder = ROOT / "work" / "key_page"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / ".env"
        previous = os.environ.get("DEEPSEEK_API_KEY")
        try:
            store_key("page-test-key", target)
            self.assertIn("DEEPSEEK_API_KEY=page-test-key", target.read_text(encoding="utf-8"))
            self.assertNotIn("page-test-key", TestClient(app).get("/ui/key").text)
        finally:
            if previous is None:
                os.environ.pop("DEEPSEEK_API_KEY", None)
            else:
                os.environ["DEEPSEEK_API_KEY"] = previous

    def test_the_page_run_opens_a_formula_without_rewriting_examples(self):
        client = TestClient(app)
        started = client.post("/ui/runs", files=_files(), data={"language": "ru", "limit_a": "50", "limit_b": "1000", "limit_c": "10000"})
        self.assertEqual(started.status_code, 200, started.text)
        view = started.json()["view"]
        self.assertEqual(view["compounds"], 15)
        self.assertEqual(view["claims"], "закрыт")
        texts = " ".join(item["text"] for item in view["formulas"])
        self.assertEqual(len(view["formulas"]), 3)
        self.assertIn("10", texts)
        self.assertIn("13", texts)
        run_id = started.json()["run_id"]
        draft = (ROOT / "work" / "gui" / run_id / "output" / "draft.json").read_text(encoding="utf-8")
        chosen = client.post(f"/ui/runs/{run_id}/formula", json={"markush_id": view["formulas"][0]["id"]})
        self.assertEqual(chosen.status_code, 200, chosen.text)
        self.assertEqual(chosen.json()["view"]["claims"], "требует экспертной проверки")
        self.assertFalse(chosen.json()["view"]["claims_export_ready"])
        updated = (ROOT / "work" / "gui" / run_id / "output" / "draft.json").read_text(encoding="utf-8")
        self.assertEqual(_field(draft, "examples"), _field(updated, "examples"))
        self.assertIn("экспертной проверки", _field(updated, "claims"))
        document = client.get(f"/ui/runs/{run_id}/docx")
        self.assertEqual(document.status_code, 200)
        figure = client.get(view["formulas"][0]["figure"])
        self.assertEqual(figure.status_code, 200)


def _files():
    names = {
        "sdf": "ISM_mols_with_activity (2).sdf",
        "xlsx": "Insilico_USP1_structures_activities.xlsx",
        "bio": "Записка Биолога (2).docx",
        "synth": "Записка Синтетика (2).docx",
    }
    opened = {key: (name, (INPUTS / name).read_bytes()) for key, name in names.items()}
    return opened


def _field(text: str, name: str) -> str:
    import json

    return json.loads(text)[name]


if __name__ == "__main__":
    unittest.main()
