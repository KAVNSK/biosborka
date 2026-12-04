import json
import tempfile
import unittest
from pathlib import Path

from patentbridge.images import decide_image, prepare_ocsr
from patentbridge.prior_art import load_cards
from patentbridge.draft import background, technical_field


class ImageDecisionTests(unittest.TestCase):
    def test_missing_config_stays_unconfigured(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(prepare_ocsr(Path(directory) / "missing.json"))

    def test_checkpoint_can_sit_in_a_weights_directory(self):
        from patentbridge.images import inspect_ocsr

        folder = Path("work") / "weights_cfg"
        weights = folder / "weights"
        weights.mkdir(parents=True, exist_ok=True)
        checkpoint = weights / "swin_base_char_aux_1m.pth"
        checkpoint.write_bytes(b"weights")
        payload = {"weights_dir": "weights", "decimer_weights": "weights"}
        for name in ("molscribe_python", "decimer_python", "segmentation_python"):
            path = folder / name
            path.write_text("x", encoding="utf-8")
            payload[name] = name
        payload["molscribe_checkpoint"] = checkpoint.name
        config = folder / "ocsr.json"
        config.write_text(json.dumps(payload), encoding="utf-8")
        prepared = prepare_ocsr(config, sdf_present=True)
        self.assertEqual(Path(prepared["molscribe_checkpoint"]).resolve(), checkpoint.resolve())
        self.assertNotIn("decimer_weights_note", prepared)
        self.assertFalse(prepared["accept_consensus"])
        report = inspect_ocsr(config)
        self.assertEqual(report["status"], "configured")
        self.assertIn("decimer_weights_note", report["config"])

    def test_sdf_run_does_not_accept_image_consensus(self):
        folder = Path("work") / "ocsr_cfg"
        folder.mkdir(parents=True, exist_ok=True)
        names = ("molscribe_python", "molscribe_checkpoint", "decimer_python", "segmentation_python")
        payload = {}
        for name in names:
            path = folder / name
            path.write_text("x", encoding="utf-8")
            payload[name] = str(path)
        config = folder / "ocsr.json"
        config.write_text(json.dumps(payload), encoding="utf-8")
        prepared = prepare_ocsr(config, sdf_present=True)
        self.assertFalse(prepared["accept_consensus"])
        decision = decide_image("CCO", None)
        self.assertEqual(decision["recognition"], "OCSR_NOT_CONFIGURED")
        self.assertFalse(decision["unresolved"])

    def test_invalid_prediction_does_not_replace_an_sdf_graph(self):
        decision = decide_image("CCO", {"validation_status": "INVALID", "predicted_smiles": "CC"})
        self.assertEqual(decision["smiles"], "CCO")
        self.assertTrue(decision["review_required"])
        self.assertTrue(decision["unresolved"])
        self.assertNotEqual((decision.get("recovery") or {}).get("selected_smiles"), "CCO")

    def test_recovered_candidate_needs_a_human_flag_when_no_sdf_exists(self):
        held = decide_image(None, {"validation_status": "INVALID"}, approve_image=False, image_name="5213457232509477365.jpg")
        self.assertEqual(held["recognition"], "INVALID")
        self.assertTrue(held["review_required"])
        self.assertIsNone(held["smiles"])
        approved = decide_image(None, {"validation_status": "INVALID"}, approve_image=True, image_name="5213457232509477365.jpg")
        self.assertEqual(approved["recognition"], "RECOVERED")
        self.assertFalse(approved["review_required"])
        self.assertTrue(approved["smiles"])

    def test_consensus_does_not_become_confirmed_without_a_flag(self):
        decision = decide_image(None, {"validation_status": "CONSENSUS", "selected_smiles": "CCO"}, approve_image=False)
        self.assertTrue(decision["review_required"])
        self.assertIsNone(decision["smiles"])


class SectionTests(unittest.TestCase):
    def test_empty_cards_say_the_background_is_missing(self):
        self.assertIn("не собран", background([], None, "ru"))

    def test_cards_keep_the_quote_and_skip_our_compound_numbers(self):
        cards = load_cards()
        self.assertGreaterEqual(len(cards), 2)
        text = background(cards, None, "ru")
        self.assertIn("WO 2023/083285", text)
        self.assertNotRegex(text, r"Соединени")
        bundle = {"scientific_data": {"assays": [{"target": "USP1/UAF1"}, {"target": "MDA-MB-436"}]}}
        self.assertIn("MDA-MB-436", technical_field(bundle, "ru"))

    def test_a_model_that_adds_a_compound_number_is_dropped(self):
        cards = [{"patent_id": "WO 1", "locator": "page 1", "quote": "USP1 is described.", "topic": "x"}]

        class Adds:
            def complete(self, system, user):
                return "Compound 4 inhibits USP1."

        self.assertNotIn("Compound 4", background(cards, Adds(), "en"))

    def test_a_paraphrase_that_drops_a_number_is_dropped(self):
        cards = [{"patent_id": "WO 1", "locator": "page 1", "quote": "Mixed at 400g for 2 min.", "topic": "x"}]

        class Drops:
            def complete(self, system, user):
                return "Смешивали на шейкере."

        self.assertIn("400", background(cards, Drops(), "ru"))

    def test_the_docx_uses_the_cspe_picture(self):
        from patentbridge.docx_export import _markush_figure

        folder = Path("work") / "figure_src" / "markush"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "CLUSTER_002.png").write_bytes(b"png-bytes")
        slots = [{
            "slot": "conservative",
            "models": [{"visualization_file": "markush/CLUSTER_002.svg", "visualization_smiles": "CCO"}],
        }]
        dest = Path("work") / "figure_out"
        result = _markush_figure(slots, dest, folder.parent)
        self.assertEqual(result.read_bytes(), b"png-bytes")


if __name__ == "__main__":
    unittest.main()
