"""Editable DOCX: four sections, one activity table, and the narrow Markush depiction when it exists."""

from __future__ import annotations

import shutil
from pathlib import Path

from docx import Document
from docx.shared import Inches
from rdkit import Chem
from rdkit.Chem import Draw


def write_docx(path: Path, draft: dict, bundle: dict, markush_slots: list[dict], figure_dir: Path, cspe_dir: Path | None = None) -> None:
    document = Document()
    titles = {
        "ru": {
            "technical_field": "Область техники",
            "background": "Уровень техники",
            "summary": "Сущность изобретения",
            "detailed_description": "Подробное описание",
            "examples": "Примеры",
            "claims": "Формула изобретения",
            "table": "Таблица активности",
            "review": "Научный комментарий",
        },
        "en": {
            "technical_field": "Technical field",
            "background": "Background",
            "summary": "Summary",
            "detailed_description": "Detailed description",
            "examples": "Examples",
            "claims": "Claims",
            "table": "Activity table",
            "review": "Scientific review",
        },
    }[draft["language"]]
    for key in ("technical_field", "background", "summary", "detailed_description", "examples", "claims"):
        document.add_heading(titles[key], level=1)
        document.add_paragraph(draft[key])
    document.add_heading(titles["table"], level=1)
    _activity_table(document, bundle, draft["language"])
    document.add_heading("Markush", level=1)
    figure = _markush_figure(markush_slots, figure_dir, cspe_dir)
    if figure is None:
        document.add_paragraph("Валидный рисунок узкого Маркуша для этого прогона отсутствует.")
    else:
        document.add_picture(str(figure), width=Inches(5.5))
        covered = []
        for model in next(item for item in markush_slots if item["slot"] == "conservative")["models"]:
            covered.extend(model["covered_compound_ids"])
        numbers = ", ".join(item.removeprefix("C") for item in covered)
        if draft["language"] == "en":
            caption = f"The narrow formula covers compounds {numbers}. The other numbers are outside this formula."
        else:
            caption = f"Узкая формула покрывает соединения {numbers}. Остальные номера в эту формулу не входят."
        document.add_paragraph(caption)
    document.add_heading(titles["review"], level=1)
    document.add_paragraph(draft["scientific_review"])
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))


def _activity_table(document: Document, bundle: dict, language: str) -> None:
    results = bundle["scientific_data"]["results"]
    numbers = [int(item["original_ids"][0]) for item in bundle["scientific_data"]["compounds"]]
    table = document.add_table(rows=1 + len(numbers), cols=3)
    header = table.rows[0].cells
    header[0].text = "N"
    header[1].text = "USP1 IC50, nM"
    header[2].text = "MDA-MB-436 IC50, nM"
    by_key = {(item["compound_id"], item["assay_id"]): item for item in results}
    for index, number in enumerate(numbers, start=1):
        cells = table.rows[index].cells
        cells[0].text = str(number)
        cells[1].text = _cell(by_key.get((f"C{number}", "usp1_enzymatic")))
        cells[2].text = _cell(by_key.get((f"C{number}", "cell_proliferation")))


def _cell(result: dict | None) -> str:
    if result is None or result["availability"] != "PRESENT":
        return "—"
    return f"{result['value']} ({result['category']})"


def _markush_figure(slots: list[dict], figure_dir: Path, cspe_dir: Path | None) -> Path | None:
    narrow = next(item for item in slots if item["slot"] == "conservative")
    if not narrow["models"]:
        return None
    figure_dir.mkdir(parents=True, exist_ok=True)
    source = narrow["models"][0].get("visualization_file")
    if source and cspe_dir is not None:
        svg = Path(cspe_dir) / source
        if svg.is_file():
            shutil.copy(svg, figure_dir / svg.name)
    smiles = narrow["models"][0].get("visualization_smiles")
    if not smiles:
        return None
    molecule = Chem.MolFromSmiles(smiles)
    if molecule is None:
        return None
    path = figure_dir / "markush_conservative.png"
    Draw.MolToFile(molecule, str(path), size=(900, 400))
    return path
