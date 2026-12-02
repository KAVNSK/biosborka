"""Pack a synthetic project from PubChem files and written lab notes.

Molfiles and pictures are the files PubChem publishes for those CID.
The notes are the paragraphs in stress_notes.py. This script only puts
the pieces into sdf, xlsx and docx. Excel itself is not installed here,
so the workbook is saved with openpyxl; the pictures inside it are not drawn here.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

from docx import Document
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage


def _notes():
    path = Path(__file__).resolve().parent / "stress_notes.py"
    spec = importlib.util.spec_from_file_location("stress_notes", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HERE = Path(__file__).resolve().parent
PUBCHEM = HERE / "pubchem"
OUT = HERE / "stress"

# number, pubchem cid, name, sdf usp1 nM, sdf cell nM
SERIES = [
    (1, 1140, "toluene", 18.7, 10),
    (2, 996, "phenol", 40, 80),
    (3, 7519, "anisole", 50, 50),
    (4, 241, "benzene", 1000, 1000),
    (5, 136177, "3-hydrazinylpropanenitrile", 10000, 10000),
    (6, 2244, "aspirin", 10001, 10001),
    (7, 2519, "caffeine", None, None),
    (8, 3672, "ibuprofen", 200, None),
    (9, 1983, "paracetamol", None, None),
    (12, 66724, "biphenyl-4-carboxylic acid", 30, 60),
    (13, 2063421, "4-methyl-biphenyl-4-carboxylic acid", 70, 90),
    (14, 2759552, "4-methoxy-biphenyl-4-carboxylic acid", 120, 400),
    (15, 616002, "4-chloro-biphenyl-4-carboxylic acid", 800, 2000),
    (16, 2782689, "4-fluoro-biphenyl-4-carboxylic acid", 1500, 3000),
]
DUPLICATE = (2, 2879, "p-cresol")
NO_ID = (931, "naphthalene")


def build(folder: Path | None = None) -> Path:
    folder = Path(folder) if folder else OUT
    folder.mkdir(parents=True, exist_ok=True)
    image_dir = folder / "images"
    image_dir.mkdir(exist_ok=True)
    records = []
    for number, cid, name, usp1, cell in SERIES:
        props = {"Compound_No": number, "PubChem_CID": cid}
        if usp1 is not None:
            props["USP1_IC50_nM"] = usp1
        if cell is not None:
            props["MDA_MB_436_IC50_nM"] = cell
        records.append(_annotate(cid, props))
        shutil.copyfile(PUBCHEM / f"{cid}.png", image_dir / f"{number}.png")
    records.append(_annotate(DUPLICATE[1], {"Compound_No": DUPLICATE[0], "PubChem_CID": DUPLICATE[1]}))
    records.append(_annotate(NO_ID[0], {"PubChem_CID": NO_ID[0]}))
    (folder / "stress_activity.sdf").write_text("".join(records), encoding="utf-8")
    _excel(folder, image_dir)
    notes = _notes()
    _biologist_note(folder / "Записка биолога stress.docx", notes)
    _chemist_note(folder / "Записка синтетика stress.docx", notes)
    manifest = {
        "structures": "PubChem 2D SDF and PNG, saved under tests/fixtures/pubchem by CID.",
        "notes": "Written notebook text in tests/fixtures/stress_notes.py, not a sentence per parser slot.",
        "compounds": [
            {"number": number, "cid": cid, "name": name}
            for number, cid, name, _usp1, _cell in SERIES
        ],
        "also_in_sdf": [
            {"number": 2, "cid": 2879, "name": "p-cresol", "role": "second structure with the same number"},
            {"cid": 931, "name": "naphthalene", "role": "PubChem record without Compound_No"},
        ],
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return folder


def _annotate(cid: int, props: dict) -> str:
    text = (PUBCHEM / f"{cid}.sdf").read_text(encoding="utf-8").replace("\r\n", "\n").strip()
    if not text.endswith("$$$$"):
        raise ValueError(f"PubChem record {cid} has no SDF end mark")
    body = text[: text.rfind("$$$$")].rstrip()
    lines = [body, ""]
    for key, value in props.items():
        lines.extend([f"> <{key}>", str(value), ""])
    lines.append("$$$$")
    return "\n".join(lines) + "\n"


def _excel(folder: Path, image_dir: Path) -> None:
    book = Workbook()
    sheet = book.active
    sheet.title = "Structures"
    sheet["A1"] = "Серия публичных стандартов"
    sheet["A3"] = "№ соединения"
    sheet["B3"] = "Химическая структура"
    sheet["C3"] = "USP1 IC50, nM"
    sheet["D3"] = "MDA-MB-436 IC50, nM"
    rows = {
        1: ("25,0", 10),
        2: (40, 80),
        3: (50, 50),
        4: (1000, "см. текст"),
        5: (10000, 10000),
        6: (10001, 10001),
        7: (None, None),
        8: (200, "н/д"),
        9: (12.5, None),
        11: (77, 88),
        12: (30, 60),
        13: (70, 90),
        14: (120, 400),
        15: (800, 2000),
        16: (1500, 3000),
    }
    for offset, number in enumerate(sorted(rows)):
        excel_row = 4 + offset
        usp1, cell = rows[number]
        sheet.cell(excel_row, 1, number)
        sheet.cell(excel_row, 3, usp1)
        sheet.cell(excel_row, 4, cell)
        sheet.row_dimensions[excel_row].height = 90
        png = image_dir / f"{number}.png"
        if png.exists():
            image = XLImage(str(png))
            image.width = 120
            image.height = 80
            image.anchor = f"B{excel_row}"
            sheet.add_image(image)
    sheet.column_dimensions["B"].width = 24
    book.save(folder / "stress_activities.xlsx")


def _biologist_note(path: Path, notes) -> None:
    document = Document()
    document.add_heading("Биология, серия публичных стандартов", level=1)
    for paragraph in notes.BIO_PARAGRAPHS:
        document.add_paragraph(paragraph)
    document.add_heading("Что не ставил или не внёс в лист", level=2)
    _table(document, notes.BIO_TABLE)
    document.save(path)


def _chemist_note(path: Path, notes) -> None:
    document = Document()
    document.add_heading("Синтез, серия публичных стандартов", level=1)
    document.add_paragraph(notes.CHEM_INTRO)
    for sample in notes.CHEM_SAMPLES:
        document.add_heading(sample["heading"], level=2)
        for paragraph in sample["body"]:
            document.add_paragraph(paragraph)
        if sample["table"]:
            _table(document, sample["table"])
    document.save(path)


def _table(document: Document, rows: list[tuple[str, str]]) -> None:
    table = document.add_table(rows=len(rows), cols=2)
    table.style = "Table Grid"
    for index, (left, right) in enumerate(rows):
        table.rows[index].cells[0].text = left
        table.rows[index].cells[1].text = right


if __name__ == "__main__":
    print(build())
