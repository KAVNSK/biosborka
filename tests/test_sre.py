import unittest

from patentbridge.sre import load_cubane_index, load_scaffold_library, recover


class SRETests(unittest.TestCase):
    def test_valid_graph_is_not_replaced(self):
        result = recover(
            "anything.jpg",
            {"validation_status": "VALID", "predicted_smiles": "CCO"},
            load_scaffold_library(),
        )
        self.assertEqual(result["status"], "UNCHANGED")
        self.assertEqual(result["selected_smiles"], "CCO")
        self.assertFalse(result["review_required"])

    def test_cubane_archive_selects_three(self):
        library = load_scaffold_library()
        index = load_cubane_index()
        self.assertEqual(len(index), 3)
        for name, row in index.items():
            result = recover(name, {"validation_status": "INVALID", "predicted_smiles": "C"}, library, cubane_index=index)
            self.assertEqual(result["selected_smiles"], row["selected_smiles"])
            self.assertTrue(result["review_required"])
            self.assertNotEqual(result["selected_smiles"], "C")


if __name__ == "__main__":
    unittest.main()
