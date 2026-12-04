import unittest
from patentbridge.patent_writer import _formalize_procedure
from patentbridge.synthesis_organizer import organise_syntheses
from patentbridge.chemistry_naming import describe_fragment
from patentbridge.claims.generator import _model_claim_text

class GeneratorTests(unittest.TestCase):
    def test_temperature_abbreviation_and_case(self):
        raw = 'Охладили до КТ. При КТ добавили 2 мл. Перемешивали при комнатной температуры 16 ч.'
        result = _formalize_procedure(raw)
        self.assertIn('до комнатной температуры', result)
        self.assertNotIn('при комнатной температуры', result.lower())
        self.assertIn('2 мл', result)
        self.assertIn('16 ч', result)

    def test_resolved_stage_reference_dedup_preserves_original(self):
        a = 'Стадия 1. Получение A\nПолучено A.\nСтадия 2. Получение B\nA (продукт стадии 1) (2 г).'
        b = a.replace('Стадия 1.', 'Стадия 4.').replace('Стадия 2.', 'Стадия 5.').replace('продукт стадии 1', 'продукт стадии 4')
        c = b.replace('Получение A', 'Получение C')
        result = organise_syntheses([{'compound_id': 'C1', 'procedure': a}, {'compound_id': 'C2', 'procedure': b}, {'compound_id': 'C3', 'procedure': c}])
        rows = result['per_compound']
        self.assertEqual(rows['C1']['stages'][1]['method_id'], rows['C2']['stages'][1]['method_id'])
        self.assertIsNone(rows['C3']['stages'][1]['method_id'])
        self.assertIn('продукт стадии 4', rows['C2']['stages'][1]['source_text'])

    def test_distinct_diazines(self):
        self.assertIn('пиримидин-2,5-диил', describe_fragment('n1c([*:1])ncc([*:2])c1')['name'])
        self.assertIn('пиридазин-3,6-диил', describe_fragment('n1nc([*:1])ccc1[*:2]')['name'])
        self.assertIn('пиразин-2,5-диил', describe_fragment('n1c([*:1])cnc([*:2])c1')['name'])

    def test_claim_scope_exact_combinations(self):
        model = {'x_variants': {'X1': 'C[*:1]', 'X2': 'N[*:1]'}, 'r_variants': {'R1': 'C[*:2]', 'R2': 'N[*:2]'}, 'allowed_combinations': [{'x_id': 'X1', 'r_id': 'R1'}, {'x_id': 'X2', 'r_id': 'R2'}]}
        text = _model_claim_text(1, 1, model)
        self.assertIn('X1/R1; X2/R2', text)
        self.assertNotIn('X1/R2', text)
        self.assertIn('таблице настоящего пункта', text)
