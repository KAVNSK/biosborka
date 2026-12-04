import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from rdkit import Chem

from patentbridge.depict import _CUBANE, place_cubane
from patentbridge.families import _import_cspe


class CubaneDepictionTests(unittest.TestCase):
    def test_draws_two_cages_without_changing_the_graph(self):
        molecule = Chem.MolFromSmiles("C12C3C4C1C5C4C3C25.C12C3C4C1C5C4C3C25")
        original = Chem.MolToSmiles(molecule)

        self.assertTrue(place_cubane(molecule))
        conformer = molecule.GetConformer()
        for cage in molecule.GetSubstructMatches(_CUBANE):
            points = [conformer.GetAtomPosition(index) for index in cage]
            depth = points[7] - points[0]
            for near, far in ((1, 6), (2, 5), (3, 4)):
                self.assertLess(((points[far] - points[near]) - depth).Length(), 1e-8)
        self.assertEqual(Chem.MolToSmiles(molecule), original)

    def test_family_renderer_prepares_core_and_substituent_grid(self):
        _import_cspe()
        from cspe.markush import render

        cube = "[*:1]C12C3C4C1C5C4C3C25"
        model = {
            "strategy": "VARIABLE_LINKER",
            "fragment_a": cube,
            "fragment_b": "[*:2]C",
            "allowed_linkers": [{"variant_id": "L1", "linker_smiles": cube}],
        }
        rendered_cages = []

        def layout(molecule):
            rendered_cages.append(place_cubane(molecule))

        with TemporaryDirectory() as output:
            path = Path(output) / "family.svg"
            render(model, path, layout=layout)
            self.assertTrue(path.is_file())
            self.assertTrue(path.with_suffix(".png").is_file())
            self.assertTrue(path.with_name("family_L.svg").is_file())
        self.assertEqual(rendered_cages, [True, True])
