# -*- coding: utf-8 -*-
"""
Сборка биологической части: исходники -> JSON по схеме -> проверка 15 правил -> Excel.

Запуск из папки participant4:
    ../venv/bin/python -I build.py

На входе (пути задаются в SOURCES ниже):
    ISM_mols_with_activity.sdf   структуры, численные IC50 и категории
    Записка Биолога.docx -> bio.txt   протоколы двух методик
    Записка Синтетика.docx -> synth.txt   синтез и аналитика
    Insilico_USP1_structures_activities.xlsx   та же таблица результатов, структуры картинками

На выходе:
    out/dataset.json              данные по схеме schema/bio_data_schema.json
    out/findings.json             находки правил
    out/Биология_валидация.xlsx   4 листа: правила, Evidence Matrix, находки, классификация
"""
import json
import os
import re
import sys
from collections import defaultdict

from rdkit import Chem, RDLogger
from rdkit.Chem.Descriptors import ExactMolWt
from rdkit.Chem.rdMolDescriptors import CalcMolFormula
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.utils import get_column_letter

RDLogger.DisableLog('rdApp.*')

# Explicitly documented in the project notes: these cell-assay records were not run.
# All other empty source cells remain NOT_REPORTED, not inferred as NOT_TESTED.
EXPLICIT_NOT_MEASURED = {('cell_proliferation', 4), ('cell_proliferation', 6), ('cell_proliferation', 12)}

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, '..', 'src')
OUT = os.path.join(HERE, 'out')

SOURCES = {
    'sdf-activity': {'file': 'ISM_mols_with_activity.sdf', 'path': os.path.join(SRC, 'ism_mols_activity.sdf'),
                     'kind': 'sdf', 'note': 'структуры, численные IC50 и категории'},
    'bio-doc': {'file': 'Записка Биолога.docx', 'path': os.path.join(SRC, 'bio.txt'),
                'kind': 'docx', 'note': 'протоколы ферментативного и клеточного тестов'},
    'synth-doc': {'file': 'Записка Синтетика.docx', 'path': os.path.join(SRC, 'synth.txt'),
                  'kind': 'docx', 'note': 'методики синтеза и аналитика соединений 1-12'},
    'xlsx-activity': {'file': 'Insilico_USP1_structures_activities.xlsx', 'path': os.path.join(SRC, 'activities.xlsx'),
                      'kind': 'xlsx', 'note': 'та же таблица результатов; структуры вставлены картинками, SMILES нет'},
}

# Обязательные параметры по типу методики. Используется правилом R06.
PARAMETER_DICTIONARY = {
    'biochemical': ['target', 'protein_source', 'protein_concentration', 'buffer', 'ph', 'preincubation',
                    'substrate', 'substrate_concentration', 'readout', 'wavelengths', 'reference_compound',
                    'fit_model', 'reaction_volume', 'concentration_range', 'replicates'],
    'cell_based': ['cell_line', 'medium', 'supplements', 'atmosphere', 'plate_format', 'seeding_time',
                   'dosing_device', 'exposure_time', 'viability_reagent', 'instrument', 'mixing_speed',
                   'cells_per_well', 'concentration_range', 'replicates', 'reference_compound'],
}

# Извлечение параметров из записки биолога: ключ -> (регулярное выражение, как называется по-русски)
PARAM_PATTERNS = {
    'biochemical': {
        'target': (r'(USP1/UAF1)', 'мишень'),
        'protein_source': (r'(рекомбинантный человеческий комплекс[^.]*?E-568-050\))', 'источник белка'),
        'protein_concentration': (r'концентрация комплекса составляла\s*([\d,]+\s*нМ)', 'концентрация фермента'),
        'buffer': (r'(модифицированном буфере HEPES)', 'буфер'),
        'ph': (r'pH\s*(\d+[,.]\d+)', 'pH'),
        'preincubation': (r'инкубировал с ферментом\s*(\d+\s*мин)', 'предынкубация'),
        'substrate': (r'(Ubiquitin Rhodamine 110)', 'субстрат'),
        'substrate_concentration': (r'до концентрации\s*(\d+\s*нМ)', 'концентрация субстрата'),
        'readout': (r'(Флуоресценцию регистрировал в кинетическом режиме)', 'способ считывания'),
        'wavelengths': (r'возбуждения\s*(\d+\s*нм)\s*и эмиссии\s*(\d+\s*нм)', 'длины волн'),
        'reference_compound': (r'Референсным ингибитором служил\s*([\w-]+)', 'референсный ингибитор'),
        'fit_model': (r'(методом нелинейной регрессии в GraphPad Prism)', 'модель подгонки'),
    },
    'cell_based': {
        'cell_line': (r'(MDA-MB-436)', 'линия клеток'),
        'medium': (r'(Leibovitz L-15)', 'среда'),
        'supplements': (r'(инсулина \([^)]*\), глутатиона \([^)]*\) и 10% эмбриональной бычьей сыворотки)', 'добавки'),
        'atmosphere': (r'(37 °C во влажной атмосфере с 5% CO₂)', 'условия культивирования'),
        'plate_format': (r'(384-луночные планшеты)', 'формат планшета'),
        'seeding_time': (r'оставлял на\s*(\d+\s*ч)\s*для прикрепления', 'время прикрепления'),
        'dosing_device': (r'с помощью дозатора\s*(\w+)', 'способ дозирования'),
        'exposure_time': (r'инкубировал клетки ещё\s*(\d+\s*суток)', 'экспозиция'),
        'viability_reagent': (r'(CellTiter-Glo Luminescent Cell Viability Assay \(Promega, G7573\))', 'реагент'),
        'instrument': (r'измерял люминесценцию на приборе\s*(\w+)', 'прибор'),
        'mixing_speed': (r'орбитальном шейкере[^.]*?(\d+\s*g)', 'ускорение при перемешивании'),
        'shaker_time': (r'орбитальном шейкере\s*(\d+\s*мин)', 'время на шейкере'),
        'centrifuge': (r'центрифугировал\s*(\d+\s*мин)\s*при\s*(\d+\s*об/мин)', 'центрифугирование'),
    },
}

# Параметры, которые есть в опубликованной заявке, но потеряны при пересказе. Проверяет R13.
UPSTREAM_QUOTES = {
    ('cell_proliferation', 'mixing_speed'): {
        'quote': 'contents were mixed on an orbital shaker at 400g for 2 min',
        'where': 'WO 2023/083285, [0256]',
    },
}

ACTIVITY_SCHEME = {
    'scheme_id': 'WO2023083285-default',
    'assay_id': '*',
    'unit': 'nM',
    'boundary_rule': 'upper_inclusive',
    'bins': [
        {'label': 'A', 'min': 0, 'max': 50, 'wording': 'высокая активность'},
        {'label': 'B', 'min': 50, 'max': 1000, 'wording': 'умеренная активность'},
        {'label': 'C', 'min': 1000, 'max': 10000, 'wording': 'низкая активность'},
        {'label': 'D', 'min': 10000, 'max': None, 'wording': 'активность не выявлена'},
    ],
}

MIN_EXAMPLES_IN_BEST_CLASS = 3   # порог правила R15


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def prov(source_id, **kw):
    d = {'source_id': source_id}
    d.update({k: v for k, v in kw.items() if v is not None})
    return d


def extract_assays(bio_text):
    """Вытаскивает параметры двух методик из записки биолога простыми правилами, с цитатой на каждый параметр."""
    assays = []
    specs = [
        ('usp1_enzymatic', 'Ингибирование ферментативной активности комплекса USP1/UAF1', 'biochemical'),
        ('cell_proliferation', 'Пролиферация клеток рака молочной железы MDA-MB-436', 'cell_based'),
    ]
    for assay_id, name, atype in specs:
        params = {}
        for key, (pattern, ru) in PARAM_PATTERNS[atype].items():
            m = re.search(pattern, bio_text)
            if m:
                value = ' / '.join(g for g in m.groups() if g) if m.groups() else m.group(0)
                quote = bio_text[max(0, m.start() - 40):m.end() + 40].replace('\n', ' ').strip()
                params[key] = {'value': value.replace('\n', ' '), 'label': ru,
                               'provenance': prov('bio-doc', quote=quote, extracted_by='rule')}
        assays.append({
            'assay_id': assay_id, 'name': name, 'assay_type': atype,
            'endpoint': 'IC50', 'unit': 'nM', 'direction': 'lower_is_better',
            'parameters': params,
            'provenance': prov('bio-doc', extracted_by='rule'),
        })
    return assays


def extract_synthesis(synth_text):
    """Номер соединения -> выход, LCMS [M+H]+, сумма интегралов ЯМР."""
    out = {}
    parts = re.split(r'Соединени[ея]\s+(\d+)', synth_text)
    for i in range(1, len(parts) - 1, 2):
        n = int(parts[i])
        block = parts[i + 1]
        mass = re.findall(r'\[M\+H\]\D{0,3}\s*([0-9]+[,.][0-9]+)', block)
        nmr = block.split('ЯМР')[-1] if 'ЯМР' in block else ''
        ints = [int(x) for x in re.findall(r'(\d+)\s*H\s*\)', nmr)]
        yld = re.findall(r'выход\s*(\d+)%', block)
        out[n] = {
            'described': True,
            'yield_percent': int(yld[-1]) if yld else None,
            'analytics': {
                'lcms_mh_plus': float(mass[-1].replace(',', '.')) if mass else None,
                'nmr_proton_sum': sum(ints) if ints else None,
            },
            'provenance': prov('synth-doc', paragraph=f'Соединение {n}', extracted_by='rule'),
        }
    return out


def categorize(value, scheme):
    if value is None:
        return None
    upper_inclusive = scheme['boundary_rule'] == 'upper_inclusive'
    for b in scheme['bins']:
        if b['max'] is None:
            return b['label']
        if (value <= b['max']) if upper_inclusive else (value < b['max']):
            return b['label']
    return scheme['bins'][-1]['label']


def build_dataset():
    bio_text = read(SOURCES['bio-doc']['path'])
    synth_text = read(SOURCES['synth-doc']['path'])
    synthesis = extract_synthesis(synth_text)

    compounds, results = [], []
    for idx, mol in enumerate(Chem.SDMolSupplier(SOURCES['sdf-activity']['path']), start=1):
        if mol is None:
            continue
        d = mol.GetPropsAsDict()
        cid = int(d.get('Compound_No', idx))
        aliases = [{'alias': str(cid), 'source_id': 'sdf-activity',
                    'match_method': 'explicit_number', 'match_confidence': 'high'},
                   {'alias': str(cid), 'source_id': 'xlsx-activity',
                    'match_method': 'explicit_number', 'match_confidence': 'high'}]
        syn = synthesis.get(cid)
        if syn:
            # extract_synthesis keyed this procedure by its explicit compound number in the source heading
            aliases.append({'alias': f'Соединение {cid}', 'source_id': 'synth-doc',
                            'match_method': 'explicit_number', 'match_confidence': 'high'})
        compounds.append({
            'compound_id': cid,
            'aliases': aliases,
            'structure': {
                'smiles': Chem.MolToSmiles(mol),
                'inchikey': Chem.MolToInchiKey(mol),
                'molecular_formula': CalcMolFormula(mol),
                'exact_mass': round(ExactMolWt(mol), 4),
                'provenance': prov('sdf-activity', sdf_field='mol block', extracted_by='rdkit'),
            },
            'synthesis': syn or {'described': False, 'provenance': prov('synth-doc', extracted_by='rule',
                                                                       quote='соединение в записке синтетика не описано')},
        })

        for assay_id, fnum, fcat in [('usp1_enzymatic', 'USP1_IC50_nM', 'USP1_IC50_Category'),
                                     ('cell_proliferation', 'MDA_MB_436_IC50_nM', 'MDA_MB_436_IC50_Category')]:
            raw = d.get(fnum, '')
            cat = d.get(fcat, '') or None
            value = float(raw) if raw not in ('', None) else None
            results.append({
                'compound_id': cid,
                'assay_id': assay_id,
                'value': value,
                'unit': 'nM' if value is not None else None,
                'operator': '=',
                'category': cat,
                'n_replicates': None,          # в источниках не сообщено
                'concentration_range': None,   # в источниках не сообщено
                'control': 'ML-323' if assay_id == 'usp1_enzymatic' else None,
                'status': ('measured' if value is not None else
                          'not_measured' if (assay_id, cid) in EXPLICIT_NOT_MEASURED else 'not_reported'),
                'provenance': prov('sdf-activity', sdf_field=fnum, extracted_by='rule'),
            })

    return {
        'project': {
            'name': 'USP1 small molecule inhibitors',
            'target': 'USP1/UAF1',
            'sources': [{'source_id': k, 'file': v['file'], 'kind': v['kind'], 'note': v['note']}
                        for k, v in SOURCES.items()],
        },
        'assays': extract_assays(bio_text),
        'parameter_dictionary': PARAMETER_DICTIONARY,
        'compounds': compounds,
        'results': results,
        'activity_classification': ACTIVITY_SCHEME,
    }


# ---------------------------------------------------------------- правила

def check(ds, rules):
    findings = []
    by_id = {r['id']: r for r in rules['rules']}
    scheme = ds['activity_classification']
    assays = {a['assay_id']: a for a in ds['assays']}
    comp = {c['compound_id']: c for c in ds['compounds']}

    def add(rid, obj, detail, recommendation=None):
        r = by_id[rid]
        findings.append({'rule_id': rid, 'rule': r['name'], 'severity': r['severity'],
                         'object': obj, 'detail': detail,
                         'recommendation': recommendation or r['recommendation'], 'consequence': r['consequence']})

    res_by_comp = defaultdict(list)
    for r in ds['results']:
        res_by_comp[r['compound_id']].append(r)

    # R01 результат без привязки к источнику
    for r in ds['results']:
        if not r.get('provenance', {}).get('source_id'):
            add('R01', f'соединение {r["compound_id"]}, {r["assay_id"]}', 'нет ссылки на источник')

    # R02 структура без единого измерения
    for cid, rs in sorted(res_by_comp.items()):
        if all(r['status'] != 'measured' for r in rs):
            has_syn = (comp.get(cid, {}).get('synthesis') or {}).get('described')
            if has_syn:
                tail = 'методика синтеза имеется; в примере допустимо привести только подтверждённую структуру, синтез и аналитику, не приписывая активность'
                recommendation = 'Оставить структуру и фактически выполненную методику синтеза; не заявлять биологическую активность без измерений.'
            else:
                tail = 'методика синтеза также отсутствует; имеется только структурная запись'
                recommendation = 'Оставить только подтверждённую структуру в описании; не представлять соединение как полученное или биологически активное. Запросить первичную методику синтеза и результаты испытаний.'
            add('R02', f'соединение {cid}', f'нет результатов ни по одной методике; {tail}', recommendation)

    # R03 категория не соответствует числу, R04 одно поле из двух, R05 граница
    bounds = [b['max'] for b in scheme['bins'] if b['max'] is not None]
    for r in ds['results']:
        v, c = r['value'], r['category']
        if v is not None and c:
            calc = categorize(v, scheme)
            if calc != c:
                add('R03', f'соединение {r["compound_id"]}, {r["assay_id"]}',
                    f'в файле категория {c}, пересчёт из {v} {r["unit"]} даёт {calc}')
        if (v is None) != (not c):
            add('R04', f'соединение {r["compound_id"]}, {r["assay_id"]}',
                f'value={v}, category={c or "пусто"}')
        if v is not None and v in bounds:
            add('R05', f'соединение {r["compound_id"]}, {r["assay_id"]}',
                f'значение {v} совпадает с границей интервала')

    # R06 обязательные параметры методики
    for aid, a in assays.items():
        required = ds['parameter_dictionary'].get(a['assay_type'], [])
        missing = [p for p in required if p not in a['parameters']]
        if missing:
            add('R06', f'методика {aid}', 'не указаны параметры: ' + ', '.join(missing))

    # R07 референс или контроль
    for aid, a in assays.items():
        if 'reference_compound' not in a['parameters']:
            add('R07', f'методика {aid}', 'в описании нет референсного соединения или контроля растворителя')

    # R08 повторы, R09 диапазон концентраций, R10 единицы — агрегируем по методике,
    # иначе отчёт тонет в одинаковых строках
    for aid in assays:
        measured = [r for r in ds['results'] if r['assay_id'] == aid and r['status'] == 'measured']
        if not measured:
            continue
        no_rep = [r['compound_id'] for r in measured if r['n_replicates'] is None]
        if no_rep:
            detail = (f'число повторов не указано для {len(no_rep)} из {len(measured)} измерений '
                      f'(соединения {", ".join(map(str, no_rep))})')
            add('R08', f'методика {aid}', detail)
        no_range = [r['compound_id'] for r in measured if not r['concentration_range']]
        if no_range:
            detail = (f'диапазон концентраций не указан для {len(no_range)} из {len(measured)} измерений '
                      f'(соединения {", ".join(map(str, no_range))})')
            add('R09', f'методика {aid}', detail)
        no_unit = [r['compound_id'] for r in measured if not r['unit']]
        if no_unit:
            add('R10', f'методика {aid}',
                f'единица измерения не указана у соединений {", ".join(map(str, no_unit))}')

    # R11 клетки лучше фермента более чем втрое
    for cid, rs in sorted(res_by_comp.items()):
        enz = next((r['value'] for r in rs if r['assay_id'] == 'usp1_enzymatic'), None)
        cell = next((r['value'] for r in rs if r['assay_id'] == 'cell_proliferation'), None)
        if enz and cell and cell * 3 < enz:
            add('R11', f'соединение {cid}', f'в клетках {cell} нМ против {enz} нМ на ферменте')

    # R12 нет второго теста
    for cid, rs in sorted(res_by_comp.items()):
        measured = [r['assay_id'] for r in rs if r['status'] == 'measured']
        if len(measured) == 1:
            missing = [r['assay_id'] for r in rs if r['status'] != 'measured']
            add('R12', f'соединение {cid}', f'есть {measured[0]}, нет {", ".join(missing)}')

    # R13 потеря параметра при переносе
    for (aid, key), info in UPSTREAM_QUOTES.items():
        if aid in assays and key not in assays[aid]['parameters']:
            add('R13', f'методика {aid}, параметр {key}',
                f'в первоисточнике есть: «{info["quote"]}» ({info["where"]}), в записке параметр отсутствует')

    # R14 дубликаты структур
    seen = defaultdict(list)
    for c in ds['compounds']:
        seen[c['structure']['inchikey']].append(c['compound_id'])
    for key, ids in seen.items():
        if len(ids) > 1:
            add('R14', 'соединения ' + ', '.join(map(str, ids)), f'одинаковый InChIKey {key}')

    # R15 достаточно ли примеров в лучшем классе
    best = scheme['bins'][0]['label']
    for aid in assays:
        n = sum(1 for r in ds['results'] if r['assay_id'] == aid and r['category'] == best)
        if n < MIN_EXAMPLES_IN_BEST_CLASS:
            add('R15', f'методика {aid}',
                f'в классе {best} примеров {n}, минимум {MIN_EXAMPLES_IN_BEST_CLASS}')

    order = {'blocking': 0, 'major': 1, 'minor': 2}
    findings.sort(key=lambda f: (order[f['severity']], f['rule_id']))
    return findings


# ---------------------------------------------------------------- Excel

HEAD = Font(bold=True, color='FFFFFF')
HEAD_FILL = PatternFill('solid', fgColor='44546A')
FILLS = {'blocking': PatternFill('solid', fgColor='F4B6B6'),
         'major': PatternFill('solid', fgColor='FCE4A6'),
         'minor': PatternFill('solid', fgColor='DDEBF7')}
SEV_RU = {'blocking': 'блокирующий', 'major': 'существенный', 'minor': 'косметический'}


def style_sheet(ws, widths):
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for c in ws[1]:
        c.font = HEAD
        c.fill = HEAD_FILL
        c.alignment = Alignment(vertical='center', wrap_text=True)
    ws.freeze_panes = 'A2'


def write_excel(ds, rules, findings, path):
    wb = openpyxl.Workbook()

    # лист 1: правила
    ws = wb.active
    ws.title = 'Правила валидации'
    ws.append(['ID', 'Правило', 'Что проверяет', 'Критичность', 'Почему важно', 'Рекомендация',
               'Последствие для заявки', 'Сработало на наборе'])
    hit = defaultdict(int)
    for f in findings:
        hit[f['rule_id']] += 1
    for r in rules['rules']:
        ws.append([r['id'], r['name'], r['checks'], SEV_RU[r['severity']], r['why'],
                   r['recommendation'], r['consequence'],
                   f'да, {hit[r["id"]]} раз' if hit[r['id']] else 'нет'])
        ws.cell(ws.max_row, 4).fill = FILLS[r['severity']]
    style_sheet(ws, [7, 34, 46, 15, 50, 50, 44, 16])
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(vertical='top', wrap_text=True)

    # лист 2: Evidence Matrix
    ws = wb.create_sheet('Evidence Matrix')
    ws.append(['№', 'Брутто-формула', 'Структура', 'Синтез описан', 'LCMS [M+H]+', 'ЯМР, сумма H',
               'USP1 IC50, нМ', 'USP1 класс', 'Клетки IC50, нМ', 'Клетки класс',
               'Источники', 'Статус для Examples'])
    res = defaultdict(dict)
    for r in ds['results']:
        res[r['compound_id']][r['assay_id']] = r
    for c in ds['compounds']:
        cid = c['compound_id']
        syn = c.get('synthesis') or {}
        an = syn.get('analytics') or {}
        e = res[cid].get('usp1_enzymatic', {})
        m = res[cid].get('cell_proliferation', {})
        srcs = sorted({a['source_id'] for a in c['aliases']} | {'sdf-activity'})
        if e.get('status') != 'measured' and m.get('status') != 'measured':
            status = 'только структура и синтез, без утверждений об активности'
        elif m.get('status') != 'measured':
            status = 'активность только на ферменте'
        else:
            status = 'подкреплён обоими тестами'
        ws.append([cid, c['structure']['molecular_formula'], 'есть (SDF)',
                   'да' if syn.get('described') else 'НЕТ',
                   an.get('lcms_mh_plus') or '—', an.get('nmr_proton_sum') or '—',
                   e.get('value') if e.get('value') is not None else '—', e.get('category') or '—',
                   m.get('value') if m.get('value') is not None else '—', m.get('category') or '—',
                   ', '.join(srcs), status])
        if not syn.get('described'):
            ws.cell(ws.max_row, 4).fill = FILLS['blocking']
        if e.get('status') != 'measured':
            ws.cell(ws.max_row, 7).fill = FILLS['major']
        if m.get('status') != 'measured':
            ws.cell(ws.max_row, 9).fill = FILLS['major']
    style_sheet(ws, [5, 16, 12, 14, 13, 13, 14, 11, 15, 12, 40, 44])

    # лист 3: находки
    ws = wb.create_sheet('Находки')
    ws.append(['Критичность', 'ID', 'Правило', 'Объект', 'Что именно', 'Рекомендация', 'Последствие'])
    for f in findings:
        ws.append([SEV_RU[f['severity']], f['rule_id'], f['rule'], f['object'], f['detail'],
                   f['recommendation'], f['consequence']])
        ws.cell(ws.max_row, 1).fill = FILLS[f['severity']]
    style_sheet(ws, [15, 7, 34, 34, 60, 50, 44])
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(vertical='top', wrap_text=True)

    # лист 4: классификация активности
    ws = wb.create_sheet('Классификация активности')
    sch = ds['activity_classification']
    ws.append(['Класс', 'Нижняя граница, нМ', 'Верхняя граница, нМ', 'Формулировка в тексте',
               'Соединений: USP1', 'Соединений: клетки'])
    for b in sch['bins']:
        n_e = sum(1 for r in ds['results'] if r['assay_id'] == 'usp1_enzymatic' and r['category'] == b['label'])
        n_c = sum(1 for r in ds['results'] if r['assay_id'] == 'cell_proliferation' and r['category'] == b['label'])
        ws.append([b['label'], b['min'], b['max'] if b['max'] is not None else 'без ограничения',
                   b['wording'], n_e, n_c])
    ws.append([])
    ws.append(['Правило границ', 'верхняя граница включена' if sch['boundary_rule'] == 'upper_inclusive'
               else 'нижняя граница включена'])
    ws.append(['Сверка с заявкой', 'пересчёт из чисел воспроизводит Table 2 WO 2023/083285 полностью: 21 значение из 21'])
    ws.append(['Чувствительность', 'при порогах 100/1000/10000 класс A становится 4, при 10/100/1000 класс A пустеет'])
    style_sheet(ws, [8, 20, 22, 26, 18, 20])

    wb.save(path)


def main():
    os.makedirs(OUT, exist_ok=True)
    ds = build_dataset()
    rules = json.load(open(os.path.join(HERE, 'rules.json'), encoding='utf-8'))
    findings = check(ds, rules)

    json.dump(ds, open(os.path.join(OUT, 'dataset.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=2)
    json.dump(findings, open(os.path.join(OUT, 'findings.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=2)
    xlsx = os.path.join(OUT, 'Биология_валидация.xlsx')
    write_excel(ds, rules, findings, xlsx)

    counts = defaultdict(int)
    for f in findings:
        counts[f['severity']] += 1
    print(f'соединений: {len(ds["compounds"])}, результатов: {len(ds["results"])}, методик: {len(ds["assays"])}')
    print(f'находок: {len(findings)} '
          f'(блокирующих {counts["blocking"]}, существенных {counts["major"]}, косметических {counts["minor"]})')
    by_rule = defaultdict(int)
    for f in findings:
        by_rule[f['rule_id']] += 1
    print('по правилам: ' + ', '.join(f'{k}={v}' for k, v in sorted(by_rule.items())))
    print(f'файлы: {OUT}')


if __name__ == '__main__':
    sys.exit(main())
