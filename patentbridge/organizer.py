"""Lossless preparation of the split organizer expert package (no LLM)."""
from pathlib import Path
import io, re, json, shutil, math
from rdkit import Chem
from docx import Document
from openpyxl import Workbook
from patentbridge.notes import read_docx
from patentbridge.supplementary import _rows, _find, extract_supplementary_zip


def prepare_expert(source: Path, target: Path) -> Path:
    source, target = Path(source), Path(target)
    if target.exists():
        raise FileExistsError(f'Нужна новая папка: {target}')
    target.mkdir(parents=True)
    if source.is_file():
        source = extract_supplementary_zip(source, target / '_raw')
    # Windows ZIP exports may encode Unicode names using #Uxxxx.
    for path in sorted(source.rglob('*'), key=lambda p: len(p.parts), reverse=True):
        decoded = re.sub(r'#U([0-9a-fA-F]{4})', lambda m: chr(int(m[1],16)), path.name)
        if decoded != path.name and source == target / "_raw":
            path.rename(path.with_name(decoded))
    def unique(name):
        found = list(source.rglob(name))
        if len(found) != 1:
            raise ValueError(f'Ожидался один файл {name}, найдено {len(found)}')
        return found[0]
    sdf = unique('Структуры_ISM.sdf')
    mapping = {}
    writer = Chem.SDWriter(str(target/'structures.sdf'))
    try:
        # RDKit on Windows cannot reliably open SDF paths containing Cyrillic.
        for n, mol in enumerate(Chem.ForwardSDMolSupplier(io.BytesIO(sdf.read_bytes()), removeHs=False),1):
            if mol is None or not mol.HasProp('IDNUMBER'):
                raise ValueError(f'Некорректная запись SDF {n}')
            code = mol.GetProp('IDNUMBER').strip()
            if not code or code in mapping:
                raise ValueError(f'Повторный или пустой IDNUMBER: {code}')
            mapping[code] = n
            mol.SetProp('Compound_No',str(n))
            writer.write(mol)
    finally:
        writer.close()
    bio = Document()
    measurements = []
    optional = target/'supplementary'; optional.mkdir()
    for filename in ['USP1_UAF1.xlsx','MDA-MB-436.xlsx']:
        p = unique(filename); shutil.copy2(p,optional/p.name)
        from openpyxl import load_workbook
        book = load_workbook(p, read_only=True, data_only=True)
        bio.add_paragraph('Биология/'+filename)
        for label, value, *_ in list(book['Записи'].values)[1:]:
            if label and value: bio.add_paragraph(f'{label}: {value}')
        book.close()
        values = {}
        for sheet, _, rows in _rows(p):
            for row in rows:
                code = _find(row,'Код образца','Образец')
                value = _find(row,'IC50, нМ','IC50, nM')
                if code is None: continue
                code = str(code).strip()
                if code not in mapping: raise ValueError(f'Неизвестный код в {filename}: {code}')
                if code in values: raise ValueError(f'Повторный код в {filename}: {code}')
                if value is not None:
                    value = float(str(value).replace(',','.'))
                    if not math.isfinite(value) or value <= 0: raise ValueError(f'Некорректное IC50: {code}')
                values[code] = value
        measurements.append(values)
    bio.save(target/'Записка Биолога.docx')
    synth=Document()
    for code,n in mapping.items():
        p=unique(code+'.docx')
        synth.add_paragraph(f'Соединение {n}')
        synth.add_paragraph('Внутренний код организаторов: '+code)
        for line in read_docx(p).splitlines(): synth.add_paragraph(line)
    synth.save(target/'Записка Синтетика.docx')
    wb=Workbook(); ws=wb.active; ws.append(['Compound_No','ISM_code','USP1_IC50_nM','MDA_MB_436_IC50_nM'])
    for code,n in mapping.items(): ws.append([n,code,measurements[0].get(code),measurements[1].get(code)])
    wb.save(target/'activity.xlsx')
    for name in ['hERG_результаты.xlsx','hERG_методика.docx','PK_результаты.xlsx','PK_методика.docx','LCMS.docx','Руководитель проекта.docx']:
        shutil.copy2(unique(name),optional/name)
    (target/'crosswalk.internal.json').write_text(json.dumps(mapping,ensure_ascii=False,indent=2),encoding='utf-8')
    # Keep extracted originals out of discover_inputs: its discovery must see only the normalized input set.
    if (target/'_raw').exists(): shutil.rmtree(target/'_raw')
    return target

if __name__ == '__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--input',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args(); print(prepare_expert(a.input,a.output))
