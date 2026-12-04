"""Acceptance checks for organizer expert input, public output and structural models."""
import json, os, re, unittest
from pathlib import Path
from docx import Document
from rdkit import Chem
from openpyxl import load_workbook
from patentbridge.supplementary import activity_category, herg_category
from patentbridge.config import EXPERT_SCHEME_PATH, load_scheme
from patentbridge.markush_registry import ConservativeMarkush
from patentbridge.docx_export import _category_cell

class ExpertChecks(unittest.TestCase):
    def test_boundaries(self):
        scheme = load_scheme(EXPERT_SCHEME_PATH)
        self.assertEqual([activity_category(x, scheme) for x in (None,0,50,50.01,1000,1000.01,10000,10001)], [None,'OUT_OF_RANGE','A','B','B','C','C','OUT_OF_RANGE'])
        self.assertEqual([herg_category(x) for x in (9.99,10,20,20.01)],['A','B','B','C'])
    def test_empty_markush(self):
        self.assertEqual(ConservativeMarkush().build([],[])['status'],'no_validated_model')
    def test_custom_display_bins(self):
        r={'availability':'PRESENT','category':'A'}
        self.assertIn('25',_category_cell(r,'usp1_enzymatic',{'bins':[{'label':'A','min':0,'max':25}]}))
    def test_run_outputs(self):
        root = os.getenv('PATENTBRIDGE_ACCEPTANCE_OUTPUT')
        if not root: self.skipTest('Set PATENTBRIDGE_ACCEPTANCE_OUTPUT to a completed expert run')
        root=Path(root)
        report=json.loads((root/'run_report.json').read_text())
        bundle=json.loads((root/'bundle.json').read_text())['scientific_data']
        self.assertEqual(report['status'],'ok',report)
        self.assertEqual(report['compounds'],32)
        self.assertEqual(report['synthesis_records'],27)
        self.assertEqual(report['assay_counts'],{'usp1_enzymatic':27,'cell_proliferation':26,'herg':5})
        self.assertEqual(report['pk_compounds'],2)
        if json.loads((root/'bundle.json').read_text(encoding='utf-8')).get('selected_markush_id'):
            self.assertEqual(report['claims_status'],'REVIEW_REQUIRED')
        else:
            self.assertEqual(report['claims_status'],'BLOCKED')
        self.assertFalse(report['claims_export_ready'])
        self.assertFalse(report['public_redaction']['exact_ic50_leaked'])
        self.assertEqual(report['public_redaction']['internal_codes_leaked'],[])
        for assay in ('usp1_enzymatic','cell_proliferation'):
            for r in bundle['results']:
                if r['assay_id']==assay and r['value'] is None: self.assertEqual(r['availability'],'MISSING')
        slots=json.loads((root/'markush_slots.json').read_text())
        if not report.get('adaptive_markush') and report.get('similarity_threshold') == 0.8:
            self.assertEqual(len(slots[0]['models']),4)
        covered=set()
        for m in slots[0]['models']:
            self.assertTrue(m['validation']['exact_set_match'])
            self.assertEqual(m['validation']['missing_molecules'],0)
            self.assertEqual(m['validation']['extra_molecules'],0)
            covered.update(m['covered_compound_ids'])
        self.assertEqual(len(covered),report['markush_covered_compounds'])
        if not report.get('adaptive_markush') and report.get('similarity_threshold') == 0.8:
            self.assertEqual(len(covered),10)
        if report.get('adaptive_markush') and report.get('similarity_threshold') == 0.6:
            self.assertGreaterEqual(len(covered),30)
        doc=Document(root/'application.docx')
        text='\n'.join([p.text for p in doc.paragraphs]+[c.text for t in doc.tables for row in t.rows for c in row.cells])
        self.assertNotRegex(text,r'(?i)\bISM\d+\b')
        self.assertNotRegex(text,r'(?i)IC50\s*[:=]?\s*\d+(?:[.,]\d+)?\s*(?:nM|нМ|µM|мкМ)')
        headings={p.text for p in doc.paragraphs if p.style.name.startswith('Heading')}
        self.assertTrue({'Сущность изобретения','Подробное описание','Примеры осуществления','Формула изобретения'}<=headings)
        self.assertTrue(any(len(t.rows)==33 for t in doc.tables))
        self.assertTrue((root/'scientific_review.docx').exists())
        self.assertEqual(len(bundle['compounds']),len({Chem.MolToSmiles(Chem.MolFromSmiles(c['smiles']),isomericSmiles=True) for c in bundle['compounds']}))
