"""Editable DOCX: four sections, one activity table, and the narrow Markush depiction when it exists."""

from __future__ import annotations

import shutil
from pathlib import Path

from docx import Document
from docx.shared import Inches
from rdkit import Chem
from rdkit.Chem import Draw, rdDepictor
from rdkit.Chem.Draw import rdMolDraw2D


def write_docx(path: Path, draft: dict, bundle: dict, markush_slots: list[dict], figure_dir: Path, cspe_dir: Path | None = None, image_records=None) -> None:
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
        if key == "examples":
            _formula_images(document, bundle, image_records or [], draft["language"])
    document.add_heading(titles["table"], level=1)
    _activity_table(document, bundle, draft["language"])
    document.add_heading("Markush", level=1)
    figures = _markush_figures(markush_slots, figure_dir, cspe_dir)
    if not figures:
        document.add_paragraph("Валидный рисунок узкого Маркуша для этого прогона отсутствует.")
    for figure, labels in figures:
        document.add_picture(str(figure), width=Inches(5.5))
        if draft["language"] == "en":
            caption = f"Narrow formula for compounds {labels}."
        else:
            caption = f"Узкая формула для соединений {labels}."
        document.add_paragraph(caption)
    _broad_figures(document, markush_slots, figure_dir, draft["language"])
    document.add_heading(titles["review"], level=1)
    document.add_paragraph(draft["scientific_review"])
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))


def heading_texts(path: Path) -> list[str]:
    document = Document(str(path))
    return [paragraph.text for paragraph in document.paragraphs if paragraph.style and paragraph.style.name.startswith("Heading")]


def _activity_table(document: Document, bundle: dict, language: str) -> None:
    results = bundle["scientific_data"]["results"]
    compounds = bundle["scientific_data"]["compounds"]
    table = document.add_table(rows=1 + len(compounds), cols=4)
    header = table.rows[0].cells
    header[0].text = "Патентный N" if language == "ru" else "Patent N"
    header[1].text = "Лабораторный N" if language == "ru" else "Laboratory N"
    header[2].text = "USP1 IC50, nM"
    header[3].text = "MDA-MB-436 IC50, nM"
    by_key = {(item["compound_id"], item["assay_id"]): item for item in results}
    for index, compound in enumerate(compounds, start=1):
        lab = str(compound["original_ids"][0])
        patent = str(compound["original_ids"][1]) if len(compound["original_ids"]) > 1 else lab
        cells = table.rows[index].cells
        cells[0].text = patent
        cells[1].text = lab
        cells[2].text = _cell(by_key.get((compound["id"], "usp1_enzymatic")))
        cells[3].text = _cell(by_key.get((compound["id"], "cell_proliferation")))


def _patent_label(bundle: dict, compound_id: str) -> str:
    compound = next((item for item in bundle["scientific_data"]["compounds"] if item["id"] == compound_id), None)
    if compound is None:
        return compound_id.removeprefix("C")
    lab = str(compound["original_ids"][0])
    patent = str(compound["original_ids"][1]) if len(compound["original_ids"]) > 1 else lab
    if patent == lab:
        return patent
    return f"{patent} (лаб. {lab})"


def _cell(result: dict | None) -> str:
    if result is None or result["availability"] != "PRESENT":
        return "—"
    return f"{result['value']} ({result['category']})"


def _markush_figures(slots: list[dict], figure_dir: Path, cspe_dir: Path | None) -> list[tuple[Path, str]]:
    narrow = next(item for item in slots if item["slot"] == "conservative")
    figures = []
    figure_dir.mkdir(parents=True, exist_ok=True)
    for index, model in enumerate(narrow["models"], start=1):
        picture = _one_figure(model, figure_dir, cspe_dir, index)
        if picture is None:
            continue
        labels = ", ".join(
            sorted(
                (item.removeprefix("C") for item in model.get("covered_compound_ids") or []),
                key=lambda value: int(value) if value.isdigit() else 0,
            )
        )
        figures.append((picture, labels))
    return figures


def _one_figure(model: dict, figure_dir: Path, cspe_dir: Path | None, index: int) -> Path | None:
    source = model.get("visualization_file")
    if source and cspe_dir is not None:
        png = (Path(cspe_dir) / source).with_suffix(".png")
        if png.is_file():
            dest = figure_dir / f"markush_{index}.png"
            shutil.copy(png, dest)
            if index == 1:
                shutil.copy(png, figure_dir / "markush_conservative.png")
            return dest
    smiles = model.get("visualization_smiles")
    if not smiles:
        return None
    molecule = Chem.MolFromSmiles(smiles)
    if molecule is None:
        return None
    path = figure_dir / f"markush_{index}.png"
    Draw.MolToFile(molecule, str(path), size=(900, 400))
    return path


def _markush_figure(slots: list[dict], figure_dir: Path, cspe_dir: Path | None) -> Path | None:
    narrow = next(item for item in slots if item["slot"] == "conservative")
    if not narrow["models"]:
        return None
    figure_dir.mkdir(parents=True, exist_ok=True)
    source = narrow["models"][0].get("visualization_file")
    if source and cspe_dir is not None:
        svg = Path(cspe_dir) / source
        ready = svg.with_suffix(".png")
        if ready.is_file():
            dest = figure_dir / "markush_conservative.png"
            shutil.copy(ready, dest)
            return dest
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


def _broad_figures(document: Document, slots: list[dict], figure_dir: Path, language: str) -> None:
    broad = next((item for item in slots if item["slot"] == "broad"), {})
    smiles = [
        item.get("smiles")
        for model in broad.get("models") or []
        for item in model.get("hypothetical") or []
        if item.get("smiles")
    ]
    if not smiles:
        return
    figure_dir.mkdir(parents=True, exist_ok=True)
    balanced = next((item for item in slots if item["slot"] == "balanced"), {})
    source = next((model for model in balanced.get("models") or [] if model.get("fragment_a")), None)
    scaffold = figure_dir / "markush_broad.png"
    if source is not None and _write_scaffold(source, scaffold):
        if language == "en":
            caption = "Broad formula. The added structure was not in the experiment and is not in the claim."
        else:
            caption = "Широкая формула. Добавленная структура в опыте не была и в пункт формулы не входит."
        document.add_paragraph(caption)
        document.add_picture(str(scaffold), width=Inches(5.5))
    for index, item in enumerate(smiles, start=1):
        molecule = Chem.MolFromSmiles(item)
        if molecule is None:
            continue
        path = figure_dir / f"markush_broad_{index}.png"
        Draw.MolToFile(molecule, str(path), size=(900, 400))
        if language == "en":
            caption = "Broad Markush formula, added structure. It is not in the source files, and no IC50 was measured."
        else:
            caption = "Широкая формула Маркуша, добавленная структура. В исходных файлах её нет, IC50 не измерялся."
        document.add_paragraph(caption)
        document.add_picture(str(path), width=Inches(5.5))


def _write_scaffold(model: dict, path: Path) -> bool:
    strategy = model.get("strategy")
    fragment_a = model.get("fragment_a")
    if not fragment_a:
        return False
    fragment_b = model.get("fragment_b")
    if strategy == "OBSERVED_RGROUP":
        molecule = Chem.MolFromSmiles(fragment_a)
        if molecule is None:
            return False
        Draw.MolToFile(molecule, str(path), size=(900, 400))
        return True
    labels = {}
    if strategy == "VARIABLE_LINKER" and fragment_b:
        parts = [fragment_a, "[*:1]-[100*]-[*:2]", fragment_b]
        labels = {100: "L"}
    elif strategy == "MULTI_REGION" and fragment_b:
        parts = [fragment_a, "[*:1]-[100*]-[*:2]", fragment_b, "[*:3]-[200*]"]
        labels = {100: "X", 200: "R"}
    elif strategy == "RECURSIVE_MULTI_REGION" and fragment_b and model.get("fragment_c"):
        parts = [fragment_a, "[*:1]-[100*]-[*:2]", fragment_b, "[*:3]-[200*]-[*:4]", model["fragment_c"]]
        labels = {100: "X", 200: "Y"}
    else:
        return False
    molecule = Chem.MolFromSmiles(".".join(parts))
    if molecule is None:
        return False
    try:
        molecule = Chem.molzip(molecule)
        Chem.SanitizeMol(molecule)
    except Exception:
        return False
    rdDepictor.Compute2DCoords(molecule)
    drawer = rdMolDraw2D.MolDraw2DCairo(1200, 500)
    for atom in molecule.GetAtoms():
        if atom.GetAtomicNum() == 0 and atom.GetIsotope() in labels:
            drawer.drawOptions().atomLabels[atom.GetIdx()] = labels[atom.GetIsotope()]
    drawer.DrawMolecule(molecule)
    drawer.FinishDrawing()
    path.write_bytes(drawer.GetDrawingText())
    return True


def _formula_images(document: Document, bundle: dict, image_records: list[dict], language: str) -> None:
    handoff = bundle.get("markush_handoff") or {}
    covered = set()
    for compound_id in handoff.get("covered_compound_ids") or []:
        if compound_id.startswith("C") and compound_id[1:].isdigit():
            covered.add(int(compound_id[1:]))
    if not covered:
        return
    by_number = {}
    for image in image_records:
        number = image.get("compound_number")
        path = image.get("path")
        if number in covered and path and Path(path).is_file():
            by_number[number] = Path(path)
    for number in sorted(by_number):
        caption = f"Соединение {number}." if language == "ru" else f"Compound {number}."
        document.add_paragraph(caption)
        document.add_picture(str(by_number[number]), width=Inches(2.4))
