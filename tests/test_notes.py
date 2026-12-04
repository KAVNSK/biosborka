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
        self.assertEqual(origin, "source")

    def test_rules_keep_nonempty_text(self):
        self.assertEqual(maybe_fill_procedure("Методика есть.", Echo()), "Методика есть.")


        path = Path(__file__).resolve().parent / "fixtures" / "open_series" / "Записка синтетика open.docx"
        if not path.exists():
            import importlib.util

            builder = Path(__file__).resolve().parent / "fixtures" / "build_open_series.py"
            spec = importlib.util.spec_from_file_location("build_open_series", builder)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            module.build()
        sections = split_synthesis(read_docx(path))
        self.assertEqual(sorted(sections), [1, 2, 99])
        self.assertIsNotNone(lcms_mass(sections[1]))
        self.assertEqual(lcms_mass(sections[2]), 999.99)
        self.assertIsNone(lcms_mass(sections[99]))
