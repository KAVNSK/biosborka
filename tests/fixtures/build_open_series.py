"""PubChem series for the family split: three anisoles, one pyridine, benzoic acids."""

from __future__ import annotations

import json
from pathlib import Path

from docx import Document
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from rdkit import Chem


HERE = Path(__file__).resolve().parent
PUBCHEM = HERE / "open_series" / "pubchem"
OUT = HERE / "open_series"

# number, cid, name, sdf usp1 nM or None, sdf cell nM or None
SERIES = [
    (1, 13264, "4-methoxydiphenylmethane", 22, 80),
    (2, 139728, "p-phenethylanisole", 35, 90),
    (3, 142489, "1-methoxy-4-(3-phenylpropyl)benzene", 60, 140),
    (4, 607964, "4-(4-methoxybenzyl)pyridine", 210, None),
    (5, 243, "benzoic acid", 18, 40),
    (6, 7470, "4-methylbenzoic acid", 40, 70),
    (7, 6318, "4-chlorobenzoic acid", 90, 200),
    (8, 7478, "4-methoxybenzoic acid", None, None),
    (9, 9973, "4-fluorobenzoic acid", 120, 260),
    (10, 938, "nicotinic acid", None, None),
]


def build(folder: Path | None = None) -> Path:
    folder = Path(folder) if folder else OUT
    folder.mkdir(parents=True, exist_ok=True)
    image_dir = folder / "images"
    image_dir.mkdir(exist_ok=True)
    records = []
    masses = {}
    for number, cid, _name, usp1, cell in SERIES:
        props = {"Compound_No": number, "PubChem_CID": cid}
        if usp1 is not None:
            props["USP1_IC50_nM"] = usp1
        if cell is not None:
            props["MDA_MB_436_IC50_nM"] = cell
        text = (PUBCHEM / f"{cid}.sdf").read_text(encoding="utf-8").replace("\r\n", "\n")
        records.append(_annotate(text, props))
        molecule = Chem.MolFromMolFile(str(PUBCHEM / f"{cid}.sdf"))
        masses[number] = Chem.rdMolDescriptors.CalcExactMolWt(molecule) + 1.007276
        (image_dir / f"{number}.png").write_bytes((PUBCHEM / f"{cid}.png").read_bytes())
    (folder / "open_activity.sdf").write_text("".join(records), encoding="utf-8")
    _excel(folder, image_dir)
    _biologist(folder / "Записка биолога open.docx")
    _chemist(folder / "Записка синтетика open.docx", masses)
    (folder / "masses.json").write_text(json.dumps({str(k): v for k, v in masses.items()}), encoding="utf-8")
    return folder


def _annotate(text: str, props: dict) -> str:
    stripped = text.strip()
    if not stripped.endswith("$$$$"):
        raise ValueError("PubChem SDF has no end mark")
    body = stripped[: stripped.rfind("$$$$")].rstrip()
    lines = [body, ""]
    for key, value in props.items():
        lines.extend([f"> <{key}>", str(value), ""])
    lines.append("$$$$")
    return "\n".join(lines) + "\n"


def _excel(folder: Path, image_dir: Path) -> None:
    book = Workbook()
    sheet = book.active
    sheet.title = "Structures"
    sheet["A1"] = "Открытая серия, не файлы организаторов"
    sheet["A3"] = "№ соединения"
    sheet["B3"] = "Химическая структура"
    sheet["C3"] = "USP1 IC50, nM"
    sheet["D3"] = "MDA-MB-436 IC50, nM"
    rows = {
        1: (22, 80),
        2: (35, 90),
        3: (60, 140),
        4: (210, None),
        5: (18, 40),
        6: ("55,0", 70),
        7: (90, "н/д"),
        8: (18.4, None),
        9: (120, 260),
        10: (None, None),
        11: (77, 88),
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
            image.width = 140
            image.height = 90
            image.anchor = f"B{excel_row}"
            sheet.add_image(image)
    sheet.column_dimensions["B"].width = 24
    book.save(folder / "open_activities.xlsx")


def _biologist(path: Path) -> None:
    document = Document()
    document.add_heading("Журнал биолога, открытая серия", level=1)
    document.add_paragraph(
        "Ставил два опыта на бензойных кислотах и на трёх анизолах с фенильным хвостом. "
        "Никотиновую кислоту в план внёс, но оба листа по ней пустые. "
        "Метоксибензойную кислоту в SDF без чисел, ответ увидел уже в таблице Excel."
    )
    document.add_paragraph(
        "По соединению 7 клеточный опыт не состоялся: в листе стоит «н/д». "
        "Ферментный IC50 там есть. Пиридиновый аналог, соединение 4, в клетку не ставил."
    )
    document.add_heading("Чего в листе нет", level=2)
    _table(
        document,
        [
            ("Соединение 10", "оба IC50 не ставил"),
            ("Соединение 4", "клеточного IC50 нет"),
            ("Строка 11", "в Excel есть числа, структуры я не видел"),
        ],
    )
    document.save(path)


def _chemist(path: Path, masses: dict[int, float]) -> None:
    document = Document()
    document.add_heading("Журнал синтетика, открытая серия", level=1)
    document.add_paragraph(
        "Гнал три анизола с разной длиной мостика и отдельно пиридин. "
        "Массу смотрел по распечатке, не по строке LC–MS из шаблона."
    )
    _sample(
        document,
        "Образец 1",
        "4-Метоксидифенилметан получили из анизола и бензилхлорида. Масло, выход 61%.",
        _mass(masses[1]),
    )
    _sample(
        document,
        "Образец 2",
        "Фенэтиланизол вели дольше, выход 44%. На распечатке масса чужая, прибор в тот день врал.",
        "999,99",
    )
    _sample(
        document,
        "Образец 99",
        "Колба с подписью «проба 99» осталась на столе. В SDF этой структуры нет.",
        None,
    )
    document.save(path)


def _sample(document: Document, heading: str, body: str, mass: str | None) -> None:
    document.add_heading(heading, level=2)
    document.add_paragraph(body)
    if mass:
        _table(document, [("Масс-спектр", f"m/z {mass} (M+H)")])


def _mass(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def _table(document: Document, rows: list[tuple[str, str]]) -> None:
    table = document.add_table(rows=len(rows), cols=2)
    table.style = "Table Grid"
    for index, (left, right) in enumerate(rows):
        table.rows[index].cells[0].text = left
        table.rows[index].cells[1].text = right


if __name__ == "__main__":
    print(build())
