"""Independently reconstruct every published model from its allowed fragments."""
import json, os, sys, unittest
from pathlib import Path
from itertools import combinations
from rdkit import Chem, DataStructs
from rdkit.Chem import rdFingerprintGenerator
from patentbridge.config import CSPE_DIR, Settings
sys.path.insert(0,str(CSPE_DIR))
from cspe.validation.markush_validator import MarkushValidator

class AdaptiveChecks(unittest.TestCase):
    def test_default_threshold(self):
        self.assertEqual(Settings().similarity_threshold,0.6)
    def test_exact_models(self):
        root=os.environ.get('PATENTBRIDGE_ACCEPTANCE_OUTPUT')
        if not root:self.skipTest('Requires completed run')
        root=Path(root); report=json.loads((root/'run_report.json').read_text()); self.assertTrue(report.get('adaptive_markush'))
        records=json.loads((root/'cspe/molecules.json').read_text()); by_id={r['molecule_id']:r['canonical_smiles'] for r in records}
        models=json.loads((root/'cspe/selected_markush_models.json').read_text()); v=MarkushValidator(); used=set()
        gen=rdFingerprintGenerator.GetMorganGenerator(radius=2,fpSize=2048,includeChirality=False)
        for model in models:
            ids=model['source_molecules']; originals=[by_id[i] for i in ids]
            self.assertFalse(used.intersection(ids)); used.update(ids)
            self.assertTrue(v.validate(model,originals)['exact_set_match'])
            fragments=v.enumerate_model(model); variants=model.get('allowed_linkers',model.get('allowed_combinations',[]))
            for f,r in zip(fragments,variants):
                for mid in r['source_molecules']:self.assertEqual(v.reconstruct(f),by_id[mid])
            fps=[gen.GetFingerprint(Chem.MolFromSmiles(s)) for s in originals]
            for a,b in combinations(fps,2):self.assertGreaterEqual(DataStructs.TanimotoSimilarity(a,b)+1e-12,report['similarity_threshold'])
            self.assertGreaterEqual(model['validation']['constant_atoms']/max(Chem.MolFromSmiles(s).GetNumHeavyAtoms() for s in originals),0.5)
        self.assertEqual(len(used),report['markush_covered_compounds'])
        self.assertGreaterEqual(len(used),30)
