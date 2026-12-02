import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from rdkit import Chem
from cspe.pipeline import CSPEPipeline
from cspe.markush import evaluate
from cspe.validation.markush_validator import MarkushValidator
ROOT=Path(__file__).resolve().parents[1]

def load(p): return json.loads(p.read_text())

class TestPipeline(unittest.TestCase):
    def test_recovered_benchmark(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/'out'; report=CSPEPipeline().run(ROOT/'examples',out)
            self.assertEqual(report['molecule_count'],13);self.assertEqual(report['selected_models'],2)
            models=load(out/'selected_markush_models.json');self.assertEqual({(m['strategy'],m['validation']['constant_atoms'],m['validation']['covered_molecules']) for m in models},{('RECURSIVE_MULTI_REGION',22,8),('VARIABLE_LINKER',24,5)})
            self.assertTrue(all(m['validation']['exact_set_match'] for m in models))
            self.assertTrue(all((out/m['visualization_file']).exists() for m in models))
            model=models[0]; molecules=load(out/'molecules.json'); group=[m for m in molecules if m['cluster_id']==model['cluster_id']]
            # Adversarial provenance mismatch: same graph set is insufficient.
            model['allowed_combinations'][0]['source_molecules']=['MISSING_ID']
            self.assertFalse(evaluate(model,group)['exact_set_match'])
    def test_invalid_duplicate_singleton(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/'out'; report=CSPEPipeline().run_smiles(['CCO','OCC','not_smiles','C.*'],out)
            self.assertEqual(report['molecule_count'],1);self.assertEqual(report['unresolved_records'],2);self.assertEqual(report['status'],'PARTIAL')
            self.assertEqual(len(load(out/'molecules.json')[0]['sources']),2)
            self.assertEqual(load(out/'clusters.json')[0]['status'],'SINGLETON_NO_MARKUSH')
    def test_stereo_not_deduplicated(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/'out';r=CSPEPipeline().run_smiles(['C[C@H](O)F','C[C@@H](O)F'],out)
            self.assertEqual(r['molecule_count'],2)
    def test_bad_labels(self):
        with self.assertRaises(ValueError):MarkushValidator.reconstruct(['C[*:1]','N[*:2]'])
    def test_image_without_models(self):
        from PIL import Image
        with TemporaryDirectory() as tmp:
            base=Path(tmp); inp=base/'input';inp.mkdir();Image.new('RGB',(32,32),'white').save(inp/'blank.png')
            out=base/'out';r=CSPEPipeline().run(inp,out)
            self.assertEqual(r['molecule_count'],0);self.assertEqual(r['status'],'PARTIAL');self.assertEqual(load(out/'unresolved.json')[0]['reason'],'OCSR_NOT_CONFIGURED')
    def test_sdf_input(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp);inp=base/'input';inp.mkdir()
            with Chem.SDWriter(str(inp/'test.sdf')) as w:w.write(Chem.MolFromSmiles('CCO'))
            r=CSPEPipeline().run(inp,base/'out');self.assertEqual(r['molecule_count'],1)

if __name__=='__main__':unittest.main()
