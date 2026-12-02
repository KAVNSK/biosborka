import unittest

from patentbridge.bundle import _new_numbers, _procedure_from_rules
from patentbridge.notes import maybe_fill_procedure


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


if __name__ == "__main__":
    unittest.main()
