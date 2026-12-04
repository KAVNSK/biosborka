"""Author a synthetic input package without importing PatentBridge or RDKit."""

import argparse
from math import cos, pi, sin
from pathlib import Path

from docx import Document
from openpyxl import Workbook
from openpyxl.drawing.image import Image as SheetImage
from openpyxl.styles import Font, PatternFill
from PIL import Image, ImageDraw, ImageFont


SUBSTITUENTS = {1: None, 2: "F", 3: "Cl", 4: "C", 5: "O"}


def graph(element):
    atoms = [(cos(i * pi / 3), sin(i * pi / 3), "C") for i in range(6)]
    bonds = [(i, (i + 1) % 6, 2 if i % 2 == 0 else 1) for i in range(6)]
    if element:
        atoms.append((1.85, 0, element))
        bonds.append((0, 6, 1))
    return atoms, bonds


def sdf_record(number, element, activity):
    atoms, bonds = graph(element)
    lines = [f"Compound {number}", "Independent graph fixture", "",
             f"{len(atoms):3}{len(bonds):3}  0  0  0  0            999 V2000"]
    lines.extend(f"{x:10.4f}{y:10.4f}{0:10.4f} {el:<3} 0  0  0  0  0  0  0  0  0  0  0  0"
                 for x, y, el in atoms)
    lines.extend(f"{i + 1:3}{j + 1:3}{order:3}  0  0  0  0" for i, j, order in bonds)
    lines.extend(("M  END", ">  <Compound_No>", str(number), "",
                  ">  <USP1_IC50_nM>", str(activity), "", "$$$$", ""))
    return "\n".join(lines)


def draw_structure(path, element, degraded=False):
    atoms, bonds = graph(element)
    points = [(102 + 52 * x, 88 - 52 * y) for x, y, _ in atoms]
    picture = Image.new("RGB", (235, 175), "white")
    d = ImageDraw.Draw(picture)
    for i, j, order in bonds:
        left, right = points[i], points[j]
        d.line((left, right), fill="black", width=3)
        if order == 2:
            p = [(0.8 * x + 0.2 * 102, 0.8 * y + 0.2 * 88) for x, y in (left, right)]
            d.line(p, fill="black", width=2)
    if element and element != "C":
        d.text(points[-1], {"O": "OH"}.get(element, element), anchor="mm",
               font=ImageFont.truetype("arial.ttf", 22), fill="black", stroke_width=2, stroke_fill="white")
    if degraded:
        d.rectangle((95, 34, 178, 76), fill="white")
        d.line((82, 57, 178, 96), fill="#a2aab5", width=3)
    picture.save(path)


def notes(path, title, paragraphs):
    document = Document()
    document.add_heading(title, 0)
    for text in paragraphs:
        document.add_paragraph(text)
    document.save(path)


def build(folder):
    folder.mkdir(parents=True, exist_ok=True)
    drawings = folder / "images"
    drawings.mkdir(exist_ok=True)
    (folder / "test_activity.sdf").write_text("".join(
        sdf_record(i, SUBSTITUENTS[i], value) for i, value in enumerate((48, 40, 1000, 7), 1)
    ), encoding="ascii")
    book = Workbook()
    sheet = book.active
    sheet.title = "Activity"
    sheet.append(["Compound_No", "Structure", "USP1_IC50_nM", "MDA_MB_436_IC50_nM"])
    for cell in sheet[1]:
        cell.font = Font(name="Arial", bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="174C78")
    sheet.freeze_panes = "C2"
    for column, width in {"A": 17, "B": 36, "C": 24, "D": 29}.items():
        sheet.column_dimensions[column].width = width
    for row, (i, enzyme, cell) in enumerate(((1, 50, 90), (2, 55.0, "н/д"), (3, 1000, 1000.01),
                                            (4, 7, None), (5, 37, 91)), 2):
        sheet.append([i, None, enzyme, cell])
        sheet.row_dimensions[row].height = 135
        path = drawings / f"compound_{i}.png"
        # Row 4 disagrees with SDF (depicted F instead of methyl). Row 5 is image-only.
        draw_structure(path, "F" if i == 4 else SUBSTITUENTS[i], degraded=i == 5)
        sheet.add_image(SheetImage(path), f"B{row}")
    book.save(folder / "test_activities.xlsx")
    notes(folder / "Записка биолога.docx", "Записка биолога", [
        "Условная серия для проверки интерфейса. Значения искусственные.",
        "Значения USP1 и MDA-MB-436 отправляю в приложенной таблице. Для образца 2 клеточного числа нет.",
        "В старой выгрузке образец 2 шёл как 40 нМ. Для демонстрации берём исправленную строку в Excel.",
        "Для образца 5 остался только рисунок. С идентификацией лучше свериться отдельно.",
        "Число независимых повторов в журнале не сохранилось.",
    ])
    notes(folder / "Записка синтетика.docx", "Записка синтетика", [
        "Номера относятся к таблице этой демонстрации. Никаких реальных опытов не проводилось.",
        "Образец 1: эталонная структура передана отдельным SDF.",
        "Образец 3: в черновике отчёта рядом с образцом указан [M+H]+ 999,99. Назначение пика требует проверки.",
        "В заметке есть запись для образца 77. Его нет в таблице и файле структур.",
    ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output)
