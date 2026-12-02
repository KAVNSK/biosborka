import unittest
from pathlib import Path

from patentbridge.bundle import _new_numbers, _procedure_from_rules
from patentbridge.notes import lcms_mass, maybe_fill_procedure, read_docx, split_synthesis


class Echo:
    def complete(self, system, user):
        return "Нагревали 12 ч и добавили 99.9 г нового реагента."


class NotesTests(unittest.TestCase):
    def test_new_numbers_are_rejected(self):
        source = "Нагревали 12 ч."
        answer = "Нагревали 12 ч и добавили 99.9 г."
        self.assertTrue(_new_numbers(answer, source))
        text, origin = _procedure_from_rules(source, Echo())
        self.assertEqual(text, source)
        self.assertEqual(origin, "rules")

    def test_rules_keep_nonempty_text(self):
        self.assertEqual(maybe_fill_procedure("Методика есть.", Echo()), "Методика есть.")

    def test_notebook_heading_and_table_mass_are_read(self):
        path = Path(__file__).resolve().parent / "fixtures" / "stress" / "Записка синтетика stress.docx"
        if not path.exists():
            import importlib.util

            builder = Path(__file__).resolve().parent / "fixtures" / "build_stress_set.py"
            spec = importlib.util.spec_from_file_location("build_stress_set", builder)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            module.build()
        sections = split_synthesis(read_docx(path))
        self.assertEqual(sorted(sections), [2, 3, 8, 99])
        self.assertEqual(lcms_mass(sections[2]), 95.05)
        self.assertEqual(lcms_mass(sections[3]), 999.99)
        self.assertIsNone(lcms_mass(sections[8]))

    def test_official_note_still_splits_on_compound_headings(self):
        path = Path(__file__).resolve().parents[1] / "inputs" / "Записка Синтетика (2).docx"
        sections = split_synthesis(read_docx(path))
        self.assertEqual(sorted(sections), list(range(1, 13)))
        self.assertEqual(lcms_mass(sections[1]), 506.2)


if __name__ == "__main__":
    unittest.main()
