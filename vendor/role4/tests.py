# -*- coding: utf-8 -*-
"""
Самотест правил: на каждое из 15 правил подаётся набор, где оно обязано сработать,
и проверяется, что оно срабатывает. Плюс проверка, что на чистом наборе молчат все.

Запуск:  ../venv/bin/python -I tests.py
"""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from build import check, build_dataset, ACTIVITY_SCHEME, PARAMETER_DICTIONARY

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = json.load(open(os.path.join(HERE, 'rules.json'), encoding='utf-8'))


def clean_dataset():
    """Набор без единой проблемы: два соединения, обе методики полные, все поля заполнены."""
    full_bio = {p: {'value': 'есть', 'label': p, 'provenance': {'source_id': 'bio-doc'}}
                for p in PARAMETER_DICTIONARY['biochemical']}
    full_cell = {p: {'value': 'есть', 'label': p, 'provenance': {'source_id': 'bio-doc'}}
                 for p in PARAMETER_DICTIONARY['cell_based']}

    def result(cid, aid, value, cat):
        return {'compound_id': cid, 'assay_id': aid, 'value': value, 'unit': 'nM', 'operator': '=',
                'category': cat, 'n_replicates': 3, 'concentration_range': '0.1-10000 nM',
                'control': 'ML-323', 'status': 'measured',
                'provenance': {'source_id': 'sdf-activity', 'sdf_field': 'IC50'}}

    def compound(cid, key):
        return {'compound_id': cid, 'aliases': [{'alias': str(cid), 'source_id': 'sdf-activity',
                                                 'match_method': 'explicit_number', 'match_confidence': 'high'}],
                'structure': {'smiles': 'CCO', 'inchikey': key, 'molecular_formula': 'C2H6O',
                              'exact_mass': 46.0419, 'provenance': {'source_id': 'sdf-activity'}},
                'synthesis': {'described': True, 'yield_percent': 40,
                              'analytics': {'lcms_mh_plus': 47.0, 'nmr_proton_sum': 6},
                              'provenance': {'source_id': 'synth-doc'}}}

    return {
        'project': {'name': 'test', 'sources': []},
        'assays': [
            {'assay_id': 'usp1_enzymatic', 'name': 'enz', 'assay_type': 'biochemical', 'endpoint': 'IC50',
             'unit': 'nM', 'parameters': full_bio, 'provenance': {'source_id': 'bio-doc'}},
            {'assay_id': 'cell_proliferation', 'name': 'cell', 'assay_type': 'cell_based', 'endpoint': 'IC50',
             'unit': 'nM', 'parameters': full_cell, 'provenance': {'source_id': 'bio-doc'}},
        ],
        'parameter_dictionary': PARAMETER_DICTIONARY,
        'compounds': [compound(1, 'AAAAAAAAAAAAAA-AAAAAAAAAA-A'), compound(2, 'BBBBBBBBBBBBBB-BBBBBBBBBB-B'),
                      compound(3, 'CCCCCCCCCCCCCC-CCCCCCCCCC-C')],
        'results': [result(1, 'usp1_enzymatic', 10.0, 'A'), result(1, 'cell_proliferation', 20.0, 'A'),
                    result(2, 'usp1_enzymatic', 30.0, 'A'), result(2, 'cell_proliferation', 40.0, 'A'),
                    result(3, 'usp1_enzymatic', 45.0, 'A'), result(3, 'cell_proliferation', 48.0, 'A')],
        'activity_classification': copy.deepcopy(ACTIVITY_SCHEME),
    }


def res(ds, cid, aid):
    return next(r for r in ds['results'] if r['compound_id'] == cid and r['assay_id'] == aid)


def break_R01(ds): res(ds, 1, 'usp1_enzymatic')['provenance'] = {}
def break_R02(ds):
    for aid in ('usp1_enzymatic', 'cell_proliferation'):
        r = res(ds, 1, aid); r['value'] = None; r['category'] = None; r['status'] = 'not_measured'
def break_R03(ds): res(ds, 1, 'usp1_enzymatic')['category'] = 'C'
def break_R04(ds): res(ds, 1, 'usp1_enzymatic')['category'] = None
def break_R05(ds):
    r = res(ds, 1, 'usp1_enzymatic'); r['value'] = 50.0; r['category'] = 'A'
def break_R06(ds): ds['assays'][0]['parameters'].pop('buffer')
def break_R07(ds): ds['assays'][0]['parameters'].pop('reference_compound')
def break_R08(ds): res(ds, 1, 'usp1_enzymatic')['n_replicates'] = None
def break_R09(ds): res(ds, 1, 'usp1_enzymatic')['concentration_range'] = None
def break_R10(ds): res(ds, 1, 'usp1_enzymatic')['unit'] = None
def break_R11(ds):
    res(ds, 1, 'usp1_enzymatic')['value'] = 1000.0
    res(ds, 1, 'usp1_enzymatic')['category'] = 'B'
    res(ds, 1, 'cell_proliferation')['value'] = 10.0
def break_R12(ds):
    r = res(ds, 1, 'cell_proliferation'); r['value'] = None; r['category'] = None; r['status'] = 'not_measured'
def break_R13(ds): ds['assays'][1]['parameters'].pop('mixing_speed')
def break_R14(ds): ds['compounds'][1]['structure']['inchikey'] = ds['compounds'][0]['structure']['inchikey']
def break_R15(ds):
    for cid in (2, 3):
        r = res(ds, cid, 'usp1_enzymatic'); r['value'] = 500.0; r['category'] = 'B'
        r = res(ds, cid, 'cell_proliferation'); r['value'] = 600.0; r['category'] = 'B'


BREAKERS = {f'R{i:02d}': globals()[f'break_R{i:02d}'] for i in range(1, 16)}


def main():
    failures = []

    base = clean_dataset()
    clean_findings = check(copy.deepcopy(base), RULES)
    if clean_findings:
        failures.append('на чистом наборе сработали правила: ' +
                        ', '.join(sorted({f['rule_id'] for f in clean_findings})))
    else:
        print('чистый набор: ни одно правило не сработало — ложных срабатываний нет')

    for rid, breaker in sorted(BREAKERS.items()):
        ds = copy.deepcopy(base)
        breaker(ds)
        fired = {f['rule_id'] for f in check(ds, RULES)}
        if rid in fired:
            print(f'{rid}: сработало как ожидалось')
        else:
            failures.append(f'{rid} не сработало на испорченном наборе (сработали: {sorted(fired) or "никто"})')

    print()
    ds = build_dataset()
    real = check(ds, RULES)
    print(f'реальный набор: {len(real)} находок, задействовано правил '
          f'{len({f["rule_id"] for f in real})} из {len(RULES["rules"])}')

    if failures:
        print('\nОШИБКИ:')
        for f in failures:
            print('  ' + f)
        return 1
    print('\nвсе 15 правил проверены')
    return 0


if __name__ == '__main__':
    sys.exit(main())
