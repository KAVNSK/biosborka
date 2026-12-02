import json
import unittest
from pathlib import Path

from patentbridge.config import INPUTS_DIR, Settings, load_scheme
from patentbridge.pipeline import run


class SchemeTests(unittest.TestCase):
    def test_default_scheme_has_four_bins(self):
        scheme = load_scheme(None)
        self.assertEqual([row["label"] for row in scheme["bins"]], ["A", "B", "C", "D"])

    def test_a_run_can_point_at_another_file(self):
        path = Path("work") / "custom_scheme.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "boundary_rule": "upper_inclusive",
                    "bins": [
                        {"label": "A", "min": 0, "max": 1},
                        {"label": "D", "min": 1, "max": None},
                    ],
                }
            ),
            encoding="utf-8",
        )
        scheme = load_scheme(path)
        self.assertEqual(scheme["bins"][0]["max"], 1)

    def test_a_file_without_bins_is_rejected(self):
        path = Path("work") / "bad_scheme.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            load_scheme(path)

    def test_output_inside_the_input_folder_is_refused_before_chemistry(self):
        with self.assertRaises(ValueError):
            run(INPUTS_DIR, INPUTS_DIR / "nested_run", Settings(api_key=""))
        self.assertFalse((INPUTS_DIR / "nested_run").exists())


if __name__ == "__main__":
    unittest.main()
