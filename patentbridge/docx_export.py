"""Export an editable patent draft and a separate scientific review."""

from __future__ import annotations

import io
import re
import shutil
from hashlib import sha256
from pathlib import Path

from docx import Document
from docx.shared import Inches, Mm, Pt, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from PIL import ImageChops, Image
from rdkit import Chem
from rdkit.Chem import Draw
from rdkit.Chem.Draw import rdMolDraw2D

from patentbridge.depict import place_cubane


def heading_texts(path: Path) -> list[str]:
    return [paragraph.text for paragraph in Document(path).paragraphs
            if paragraph.style and paragraph.style.name.startswith("Heading")]


def write_docx(path: Path, draft: dict, bundle: dict, markush_slots: list[dict], figure_dir: Path, cspe_dir: Path | None = None, image_records=None, unified=None, pct_claims=None) -> None:
    """Write a readable public-facing patent draft with publication-safe data."""
    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Inches(8.27), Inches(11.69)
    section.top_margin = section.bottom_margin = Mm(20)
    section.left_margin = Mm(25)
    section.right_margin = Mm(20)
    normal = document.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(12)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = 1.5
    normal.paragraph_format.keep_with_next = False
    normal.paragraph_format.keep_together = False
    for name in ("Title", "Heading 1", "Heading 2", "Heading 3"):
        document.styles[name].font.name = "Times New Roman"
        document.styles[name].font.color.rgb = RGBColor(0,0,0)
        document.styles[name]._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
        document.styles[name]._element.rPr.rFonts.set(qn("w:cs"), "Times New Roman")
        document.styles[name].paragraph_format.space_before = Pt(8)
        document.styles[name].paragraph_format.space_after = Pt(4)
        if name != "Title": document.styles[name].font.size = Pt(12)
    document.styles["Heading 3"].paragraph_format.keep_with_next = False
    document.styles["Heading 3"].paragraph_format.keep_together = False
    footer = section.footer.paragraphs[0]
    footer.alignment = 1
    field = OxmlElement("w:fldSimple"); field.set(qn("w:instr"), "PAGE"); footer._p.append(field)
    language = draft.get("language") or "ru"
    ru = language != "en"
    document.add_heading(draft.get("application_title") or ("Patent application draft" if not ru else "Черновик патентной заявки"), level=0)
    warning = "ЧЕРНОВИК ДЛЯ НАУЧНОЙ И ПАТЕНТНОЙ ПРОВЕРКИ — НЕ ДЛЯ ПОДАЧИ" if ru else "DRAFT FOR SCIENTIFIC AND PATENT REVIEW — NOT FOR FILING"
    paragraph = document.add_paragraph(warning)
    if paragraph.runs:
        paragraph.runs[0].bold = True

    titles = {
        "technical_field": "Область техники" if ru else "Technical field",
        "background": "Уровень техники" if ru else "Background",
        "technical_problem": "Задача изобретения" if ru else "Technical problem",
        "technical_result": "Технический результат" if ru else "Technical result",
        "summary": "Сущность изобретения" if ru else "Summary",
        "drawings_description": "Краткое описание чертежей" if ru else "Brief description of drawings",
        "detailed_description": "Подробное описание" if ru else "Detailed description",
        "examples": "Примеры осуществления" if ru else "Examples",
        "claims": "Формула изобретения" if ru else "Claims",
    }
    document.add_heading("Реферат" if ru else "Abstract", level=1)
    document.add_paragraph(draft.get("abstract", ""))
    for key in ("technical_field", "background", "technical_problem", "technical_result", "summary", "drawings_description", "detailed_description"):
        document.add_heading(titles[key], level=1)
        for block in draft.get(key, "").split("\n\n"):
            text = block.strip()
            if key == "detailed_description" and text.startswith((
                "Широкая формула не построена:", "Широкая формула проверена.",
                "Широкая формула Маркуша нарисована в разделе Markush.",
                "No broad formula is built:", "The broad formula was checked.",
                "The broad Markush formula is drawn in the Markush section.",
            )):
                continue
            if text:
                document.add_paragraph(text)

    if unified and unified.get("status") == "EXACT_SHARED_TEMPLATE":
        _unified_definition(document, unified, bundle, figure_dir, ru)
    proposals = (pct_claims or {}).get("claims", []) if not ru else draft.get("claim_candidates", [])
    proposed_types = {item["type"] for item in proposals
                      if item.get("proposal_only") and item.get("validation_decision") != "BLOCK"}
    if proposed_types:
        _proposed_embodiments(document, proposed_types, ru)
    _markush_definitions(document, markush_slots, bundle, figure_dir, cspe_dir, ru)

    common_methods = draft.get("common_methods") or []
    if common_methods:
        document.add_heading("Общие методики синтеза" if ru else "Common synthesis procedures", level=1)
        compound_by_id = {item["id"]: item for item in bundle.get("scientific_data", {}).get("compounds", [])}
        for method_index, method in enumerate(common_methods, start=1):
            labels = []
            for cid in method.get("compound_ids") or []:
                compound = compound_by_id.get(cid)
                if compound:
                    originals = compound.get("original_ids") or []
                    labels.append(str(originals[1]) if len(originals) > 1 else str(originals[0]))
            heading = (method.get("display_id") or (f"Общая методика {method_index}" if ru else f"Common procedure {method_index}")) + (": общая экспериментальная стадия" if ru else ": common experimental stage")
            labels.sort(key=lambda x: int(x) if x.isdigit() else 0)
            if labels:
                heading += ("; использована в примерах " if ru else "; used in examples ") + ", ".join(labels)
            document.add_heading(heading, level=2)
            for block in str(method.get("text") or "").split("\n"):
                if block.strip():
                    if block.strip().startswith(("Стадия ", "Stage ")):
                        document.add_heading(block.strip(), level=3)
                    else:
                        document.add_paragraph(block.strip())

    document.add_heading(titles["examples"], level=1)
    _write_examples(document, draft.get("examples", ""), bundle, figure_dir, ru)

    document.add_heading("Сводная таблица биологической активности" if ru else "Summary of biological activity", level=1)
    _activity_table(document, bundle, language)
    _pk_table(document, bundle, language)

    document.add_heading(titles["claims"], level=1)
    candidates = draft.get("claim_candidates") or []
    if pct_claims is not None and not pct_claims["claims"]:
        document.add_paragraph("An English structural claim could not be generated from the verified input.")
    elif pct_claims is not None:
        document.add_paragraph("DRAFT PCT CLAIM FOR EXPERT REVIEW")
        document.add_paragraph(pct_claims["claims"][0]["text"])
        scope = pct_claims["structural_scope"]
        _unified_scaffold_picture(document, scope["positions"])
        _unified_fragment_table(document, scope["positions"], figure_dir, False)
        table = document.add_table(rows=1, cols=1)
        table.style = "Table Grid"
        table.rows[0].cells[0].text = "Permitted ordered combinations for claim 1"
        for entry in scope["allowed"]:
            table.add_row().cells[0].text = " / ".join(entry["fragments"])
        for claim in pct_claims["claims"][1:]:
            document.add_paragraph(claim["text"])
    elif candidates:
        document.add_paragraph("ПРОЕКТЫ ДЛЯ ЭКСПЕРТНОГО РАССМОТРЕНИЯ. Автоматическая проверка не заменяет проверку специалистом по патентному праву, оценку новизны, единства и достаточности раскрытия." if ru else "DRAFT CANDIDATES FOR EXPERT REVIEW. Automated checks do not replace patent counsel review, novelty, unity or sufficiency assessment.")
        core = [item for item in candidates if item.get("type") not in {"COMPOSITION", "THERAPEUTIC_USE"}]
        if core:
            document.add_heading("Структурные пункты" if ru else "Structural claims", level=2)
            for item in core:
                document.add_paragraph(item.get("text") or "")
                _claim_structures(document, item, bundle, markush_slots, figure_dir, cspe_dir)
        for item in candidates:
            if item.get("type") in proposed_types and item.get("proposal_only") and item.get("validation_decision") != "BLOCK":
                document.add_paragraph(item["text"])
    else:
        document.add_paragraph(draft.get("claims", ""))
    # Unapproved broad structures remain in the internal artifacts only.

    path.parent.mkdir(parents=True, exist_ok=True)
    _table_layout(document)
    document.save(str(path))


def _proposed_embodiments(document, types, ru):
    document.add_heading("Предлагаемые варианты осуществления" if ru else "Proposed embodiments", level=2)
    if "COMPOSITION" in types:
        document.add_paragraph(
            "Предлагается фармацевтическая композиция, содержащая раскрытое соединение и фармацевтически приемлемый носитель. Экспериментальная рецептура не описана."
            if ru else "A pharmaceutical composition comprising a disclosed compound and a pharmaceutically acceptable carrier is proposed. An experimental formulation is not disclosed."
        )
    if "THERAPEUTIC_USE" in types:
        document.add_paragraph(
            "Предлагается применение раскрытого ингибитора USP1 при онкологических заболеваниях, ассоциированных с нарушением репарации ДНК. Представленные исследования не устанавливают клиническую эффективность или безопасность."
            if ru else "The disclosed USP1 inhibitor is proposed for use in cancers associated with impaired DNA repair. The reported studies do not establish clinical efficacy or safety."
        )


def _unified_definition(document, model, bundle, figure_dir, ru):
    from patentbridge.draft import patent_and_lab
    from patentbridge.unified_breadth import build_graph

    document.add_heading("Единая узкая формула Маркуша" if ru else "Unified narrow Markush formula", level=2)
    _unified_scaffold_picture(document, model["positions"])
    document.add_paragraph("Позиции соединяются по одинаково пронумерованным точкам. Разрешены только сочетания из таблицы."
                           if ru else "Join identically numbered attachment points. Only the listed combinations are allowed.")
    _unified_fragment_table(document, model["positions"], figure_dir, ru)
    labels = {}
    for compound in bundle["scientific_data"]["compounds"]:
        graph = Chem.MolFromSmiles(compound.get("smiles") or "")
        if graph and graph.GetNumAtoms():
            labels.setdefault(Chem.MolToSmiles(graph, isomericSmiles=True), []).append(str(patent_and_lab(compound)[0]))
    combinations = document.add_table(rows=1, cols=2)
    combinations.style = "Table Grid"
    combinations.rows[0].cells[0].text = "Соединение" if ru else "Compound"
    combinations.rows[0].cells[1].text = "Сочетание фрагментов" if ru else "Fragment combination"
    for choice in model["allowed"].values():
        graph = build_graph(model["positions"], choice)
        row = combinations.add_row()
        row.cells[0].text = ", ".join(labels.get(graph, [])) or "—"
        row.cells[1].text = " / ".join(choice)


def _unified_scaffold_picture(document, positions):
    from patentbridge.unified_markush import draw_unified_scaffold

    image = draw_unified_scaffold(positions)
    white = Image.new("RGB", image.size, "white")
    bounds = ImageChops.difference(image, white).getbbox()
    stream = io.BytesIO()
    image.crop(bounds).save(stream, format="PNG")
    stream.seek(0)
    document.add_picture(stream, width=Inches(4.5))
    document.paragraphs[-1].alignment = 1


def _unified_fragment_table(document, positions, figure_dir, ru):
    table = document.add_table(rows=1, cols=2)
    table.style = "Table Grid"
    table.rows[0].cells[0].text = "Вариант" if ru else "Variant"
    table.rows[0].cells[1].text = "Фрагмент" if ru else "Fragment"
    for slot in positions:
        for key, variant in slot["variants"].items():
            path = _fragment_figure(variant["smiles"], figure_dir, "unified", key)
            if not path:
                raise ValueError(f"Cannot draw unified fragment {key}")
            row = table.add_row()
            row.cells[0].text = key
            row.cells[1].paragraphs[0].add_run().add_picture(str(path), width=Inches(1.6))


def _claim_structures(document, item, bundle, slots, figure_dir, cspe_dir):
    from patentbridge.chemistry_naming import variable_definitions
    from patentbridge.draft import patent_and_lab
    models = next((s.get("models", []) for s in slots if s.get("slot") == "conservative"), [])
    if item.get("type") == "COMPOUND_GENUS":
        model = next((m for m in models if m.get("id") == item.get("markush_id")), None)
        if not model:
            raise ValueError("Claim model missing")
        pic = _one_figure(model, figure_dir, cspe_dir, item["formula_number"])
        if not pic:
            raise ValueError("Claim scaffold drawing missing")
        document.add_picture(str(pic), width=Inches(4.7))
        # Fixed fragments with mapped attachment points remove ambiguity of
        # asymmetric variable orientation in the symbolic scaffold drawing.
        fixed = [(key, model.get(key)) for key in ("fragment_a", "fragment_b", "fragment_c") if model.get(key)]
        if fixed:
            document.add_paragraph("Постоянные фрагменты общей формулы с обозначениями точек присоединения:")
            fixed_table = document.add_table(rows=1, cols=2)
            fixed_table.style = "Table Grid"
            fixed_table.rows[0].cells[0].text = "Фрагмент"
            fixed_table.rows[0].cells[1].text = "Структура"
            for key, smiles in fixed:
                cells = fixed_table.add_row().cells
                cells[0].text = key.rsplit("_", 1)[-1].upper()
                image = _fragment_figure(smiles, figure_dir, model["id"], key)
                if not image:
                    raise ValueError("Claim fixed fragment drawing missing")
                cells[1].paragraphs[0].add_run().add_picture(str(image), width=Inches(2.3))
        rows = variable_definitions(model, "ru")
        table = document.add_table(rows=1, cols=3)
        table.style = "Table Grid"
        for cell, label in zip(table.rows[0].cells, ("Обозначение", "Определение", "Структура фрагмента")):
            cell.text = label
        for row in rows:
            cells = table.add_row().cells
            cells[0].text = row["variable_id"]
            cells[1].text = row["name"]
            image = _fragment_figure(row["canonical_smiles"], figure_dir, model["id"], row["variable_id"])
            if not image:
                raise ValueError("Claim fragment drawing missing")
            cells[2].paragraphs[0].add_run().add_picture(str(image), width=Inches(1.4))
        document.add_paragraph("Атомы, соседние с одинаково обозначенными точками присоединения, связаны между собой; метки не являются атомами соединения. Допустимы только перечисленные сочетания переменных.")
    elif item.get("type") == "COMPOUND_SPECIFIC":
        ids = item.get("covered_compound_ids") or []
        compounds = [c for c in bundle["scientific_data"]["compounds"] if c["id"] in ids]
        if len(compounds) != 1 or not compounds[0].get("smiles") or Chem.MolFromSmiles(compounds[0]["smiles"]) is None:
            raise ValueError("Claim structure missing")
        compound = compounds[0]
        number, _ = patent_and_lab(compound)
        _structure_figure(document, compound, figure_dir, int(number))


def _markush_definitions(document, slots, bundle, figure_dir, cspe_dir, ru):
    """Render exact structures and human-readable variable tables, not raw SMILES."""
    from patentbridge.draft import _covered_labels
    from patentbridge.chemistry_naming import variable_definitions

    models = next(item for item in slots if item["slot"] == "conservative")["models"]
    if not models:
        return
    document.add_heading("Общие структуры и допустимые заместители" if ru else "General structures and permitted substituents", level=2)
    for index, model in enumerate(models, 1):
        label = f"Формула {index}" if ru else f"Formula {index}"
        document.add_heading(f"{label} — " + _covered_labels(model, bundle, "ru" if ru else "en"), level=3)
        pic = _one_figure(model, figure_dir, cspe_dir, index)
        if pic:
            document.add_picture(str(pic), width=Inches(5.6))
        document.add_paragraph("Метки точек присоединения с одинаковым номером обозначают соединяемые атомы фрагментов; сами метки не входят в конечную молекулу." if ru else "Matching attachment-point labels indicate atoms joined between fragments; the labels are not atoms in the final molecule.")
        rows = variable_definitions(model, "ru" if ru else "en")
        if rows:
            table = document.add_table(rows=1, cols=4)
            table.style = "Table Grid"
            table.autofit = False
            for col, width in zip(table.columns, (0.95, 2.5, 1.15, 1.7)):
                col.width = Inches(width)
            table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
            for cell, label_text in zip(table.rows[0].cells, ("Обозначение" if ru else "Variable", "Описание" if ru else "Description", "Молекулярная формула" if ru else "Molecular formula", "Структура" if ru else "Structure")):
                cell.text = label_text
            for row in rows:
                cells = table.add_row().cells
                for cell, width in zip(cells, (0.95, 2.5, 1.15, 1.7)):
                    cell.width = Inches(width)
                cells[0].text = str(row.get("variable_id") or "—")
                cells[1].text = str(row.get("name") or ("структурный фрагмент" if ru else "structural fragment"))
                cells[2].text = str(row.get("formula") or "—")
                image = _fragment_figure(row.get("canonical_smiles"), figure_dir, model.get("id"), row.get("variable_id"))
                if image:
                    cells[3].paragraphs[0].add_run().add_picture(str(image), width=Inches(1.5))
            document.add_paragraph("Молекулярные формулы фрагментов включают атомы-заглушки (*) для обозначения точек присоединения и не являются формулами целых соединений." if ru else "Fragment molecular formulae include dummy atoms (*) to indicate attachment points and are not formulae of complete compounds.")
        combinations = model.get("allowed_combinations") or model.get("allowed_linkers") or []
        if combinations:
            document.add_paragraph("Разрешённые сочетания переменных (только перечисленные комбинации):" if ru else "Permitted variable combinations (only the enumerated combinations):")
            table = document.add_table(rows=1, cols=2)
            table.style = "Table Grid"
            table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
            table.rows[0].cells[0].text = "Сочетание" if ru else "Combination"
            table.rows[0].cells[1].text = "Исходные соединения" if ru else "Observed compounds"
            source_labels = {}
            if cspe_dir is not None:
                molecules_path = Path(cspe_dir) / "molecules.json"
                if molecules_path.is_file():
                    import json
                    compound_by_lab = {}
                    for compound in bundle.get("scientific_data", {}).get("compounds", []):
                        originals = compound.get("original_ids") or []
                        if originals:
                            patent = str(originals[1]) if len(originals) > 1 else str(originals[0])
                            compound_by_lab[str(originals[0])] = patent
                    for molecule in json.loads(molecules_path.read_text(encoding="utf-8")):
                        raw = None
                        for source in molecule.get("sources") or []:
                            raw = ((source.get("metadata") or {}).get("original_properties") or {}).get("Compound_No")
                            if raw is not None:
                                break
                        if raw is not None:
                            source_labels[str(molecule.get("molecule_id"))] = compound_by_lab.get(str(raw), str(raw))
            for combination in combinations:
                parts = [str(combination[key]) for key in ("x_id", "y_id", "r_id", "variant_id") if combination.get(key)]
                observed = [source_labels.get(str(mid)) for mid in combination.get("source_molecules") or []]
                observed = sorted({item for item in observed if item}, key=lambda value: int(value) if value.isdigit() else value)
                cells = table.add_row().cells
                cells[0].text = "/".join(parts) if parts else "—"
                cells[1].text = ", ".join(observed) if observed else ("проверено по исходным структурам" if ru else "checked against source structures")
        document.add_paragraph("Независимое комбинирование всех значений переменных не разрешено. Структурное совпадение не подтверждает синтез, активность или патентоспособность каждого варианта." if ru else "Independent combination of all variable values is not permitted. Structural agreement does not establish synthesis, activity or patentability of every variant.")


def _fragment_figure(smiles, figure_dir, model_id, variable_id):
    if not smiles:
        return None
    molecule = Chem.MolFromSmiles(str(smiles))
    if molecule is None:
        return None
    folder = Path(figure_dir) / "variables"
    folder.mkdir(parents=True, exist_ok=True)
    safe_model = re.sub(r"[^A-Za-z0-9_-]+", "_", str(model_id or "model"))
    safe_var = re.sub(r"[^A-Za-z0-9_-]+", "_", str(variable_id or "var"))
    digest = sha256(str(smiles).encode()).hexdigest()[:12]
    path = folder / f"{safe_model}_{safe_var}_{digest}.png"
    if not path.is_file():
        place_cubane(molecule)
        drawer = rdMolDraw2D.MolDraw2DCairo(650, 360)
        options = drawer.drawOptions()
        options.useBWAtomPalette()
        options.bondLineWidth = 2.5
        for atom in molecule.GetAtoms():
            if atom.GetAtomicNum() == 0:
                map_number = atom.GetAtomMapNum()
                options.atomLabels[atom.GetIdx()] = f"*{map_number}" if map_number else "*"
        drawer.DrawMolecule(molecule)
        drawer.FinishDrawing()
        path.write_bytes(drawer.GetDrawingText())
    return path


def _write_examples(document: Document, examples: str, bundle: dict, figure_dir: Path, ru: bool) -> None:
    compounds = bundle["scientific_data"].get("compounds") or []
    by_patent = {}
    for compound in compounds:
        originals = compound.get("original_ids") or []
        patent = str(originals[1]) if len(originals) > 1 else str(originals[0])
        by_patent[patent] = compound
    import re
    blocks = [block.strip() for block in re.split(r"(?=^(?:Пример|Example)\s+\d+\.)", examples or "", flags=re.MULTILINE) if block.strip()]
    for block in blocks:
        lines = block.splitlines()
        heading = lines[0].strip()
        document.add_heading(heading, level=2)
        match = __import__("re").search(r"(?:Пример|Example)\s+(\d+)", heading)
        if match:
            compound = by_patent.get(match.group(1))
            if compound is not None:
                _structure_figure(document, compound, figure_dir, int(match.group(1)))
        body = "\n".join(lines[1:]).strip()
        for paragraph in [part.strip() for part in body.splitlines() if part.strip()]:
            if paragraph.startswith(("Стадия ", "Stage ")):
                document.add_heading(paragraph, level=3)
            else:
                document.add_paragraph(paragraph)


def _structure_figure(document: Document, compound: dict, figure_dir: Path, number: int) -> None:
    smiles = compound.get("smiles")
    if not smiles:
        return
    molecule = Chem.MolFromSmiles(smiles)
    if molecule is None:
        return
    folder = Path(figure_dir) / "structures"
    folder.mkdir(parents=True, exist_ok=True)
    image = folder / f"compound_{number}.png"
    place_cubane(molecule)
    # Regenerate: a previous run may have cached the flattened RDKit layout.
    Draw.MolToFile(molecule, str(image), size=(900, 500), kekulize=True)
    document.add_picture(str(image), width=Inches(4.0))


def _activity_table(document: Document, bundle: dict, language: str) -> None:
    results = bundle["scientific_data"]["results"]
    compounds = bundle["scientific_data"]["compounds"]
    table = document.add_table(rows=1 + len(compounds), cols=4)
    table.style = "Table Grid"
    table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    header = table.rows[0].cells
    headers = ["Соединение" if language == "ru" else "Compound", "USP1/UAF1, IC50" , "MDA-MB-436, IC50", "hERG, IC50"]
    for cell, label in zip(header, headers):
        cell.text = label
    by_key = {(item["compound_id"], item["assay_id"]): item for item in results}
    import json
    scheme_record = next((e for e in bundle["scientific_data"].get("evidence", []) if e.get("id") == "E-ACTIVITY-SCHEME"), None)
    scheme = json.loads(scheme_record["original_text"]) if scheme_record else {}
    for index, compound in enumerate(compounds, start=1):
        originals = compound.get("original_ids") or []
        patent = str(originals[1]) if len(originals) > 1 else str(originals[0])
        cells = table.rows[index].cells
        cells[0].text = patent
        for column, assay_id in enumerate(("usp1_enzymatic", "cell_proliferation", "herg"), start=1):
            cells[column].text = _category_cell(by_key.get((compound["id"], assay_id)), assay_id, scheme, language)


def _category_cell(result: dict | None, assay_id: str, scheme: dict | None = None, language: str = "ru") -> str:
    if result is None or result.get("availability") != "PRESENT":
        return "—"
    category = result["category"]
    if category == "OUT_OF_RANGE":
        return "out of range" if language == "en" else "вне диапазона"
    if not category:
        return "—"
    if assay_id == "herg":
        ranges = {"A": "IC50 < 10 µM", "B": "10 ≤ IC50 ≤ 20 µM", "C": "IC50 > 20 µM"}
    else:
        ranges = {}
        for row in (scheme or {}).get("bins", []):
            lo, hi = row.get("min", 0), row.get("max")
            unit = "nM" if language == "en" else "нМ"
            ranges[row["label"]] = f">{lo}–{hi} {unit}" if hi is not None else f">{lo} {unit}"
    return f"{category} ({ranges[category]})" if category in ranges else str(category)


def _pk_table(document: Document, bundle: dict, language: str) -> None:
    results = [item for item in bundle["scientific_data"].get("results", []) if item.get("assay_id") == "pk_oral_rat" and item.get("availability") == "PRESENT"]
    if not results:
        return
    by_compound = {}
    for item in results:
        by_compound.setdefault(item["compound_id"], {})[item["endpoint"]] = item
    compounds = {item["id"]: item for item in bundle["scientific_data"].get("compounds", [])}
    document.add_heading("Фармакокинетические данные" if language == "ru" else "Pharmacokinetic data", level=1)
    table = document.add_table(rows=1 + len(by_compound), cols=6)
    table.style = "Table Grid"
    headers = ["Соединение", "Доза", "Cmax", "T1/2", "AUC0–24", "Мозг/плазма, 4 ч"] if language == "ru" else ["Compound", "Dose", "Cmax", "T1/2", "AUC0–24", "Brain/plasma, 4 h"]
    for cell, label in zip(table.rows[0].cells, headers):
        cell.text = label
    for row_index, (cid, values) in enumerate(sorted(by_compound.items()), start=1):
        compound = compounds.get(cid, {})
        originals = compound.get("original_ids") or []
        patent = str(originals[1]) if len(originals) > 1 else str(originals[0])
        row = table.rows[row_index].cells
        row[0].text = patent
        endpoint_map = {"Доза": 1, "Cmax": 2, "T1/2": 3, "AUC0–24": 4, "Отношение мозг/плазма через 4 ч": 5}
        for endpoint, col in endpoint_map.items():
            item = values.get(endpoint)
            row[col].text = "—" if item is None else f"{item['value']:g} {item.get('unit') or ''}".strip()


def write_review_docx(path: Path, bundle: dict, findings: list[dict], report: dict | None = None, gap_report: dict | None = None, claims_validation: dict | None = None, consolidation: dict | None = None, sar_report: dict | None = None, prior_art_report: dict | None = None, synthesis_organization: dict | None = None) -> None:
    """Create a separate internal QC report; never append it to the public application."""
    document = Document()
    section = document.sections[0]
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    section.top_margin = section.bottom_margin = Mm(20)
    section.left_margin = section.right_margin = Mm(20)
    for style_name in ("Normal", "Heading 1", "Heading 2", "Heading 3"):
        style = document.styles[style_name]
        style.font.name = "Times New Roman"
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    document.styles["Normal"].font.size = Pt(10)
    document.styles["Normal"].paragraph_format.line_spacing = 1.15
    document.styles["Normal"].paragraph_format.space_after = Pt(2)
    document.add_heading("Внутренний научно-технический отчёт PatentBridge", level=0)
    document.add_paragraph("Служебный документ. Содержит внутренние идентификаторы и исходные численные данные; не предназначен для передачи как публичная заявка.")
    data = bundle.get("scientific_data", {})
    document.add_heading("Сводка", level=1)
    document.add_paragraph(f"Структур: {len(data.get('compounds', []))}; методик синтеза: {len(data.get('syntheses', []))}; записей результатов: {len(data.get('results', []))}; непустых значений: {sum(r.get('value') is not None for r in data.get('results', []))}.")
    if report:
        document.add_paragraph(f"Статус проверки: {report.get('status')}; статус притязаний: {report.get('claims_status')}.")
    document.add_heading("Замечания валидатора", level=1)
    if not findings:
        document.add_paragraph("Формализованные правила не выявили замечаний.")
    for item in findings:
        document.add_paragraph(f"{item.get('rule_id')} — {item.get('object')}: {item.get('detail')}\nРекомендация: {item.get('recommendation')}")
    if gap_report:
        document.add_heading("Научные пробелы и противоречия v2.2", level=1)
        document.add_paragraph(f"Статус: {gap_report.get('status')}; счётчики: {gap_report.get('counts')}")
        for item in gap_report.get("findings", []):
            document.add_paragraph(f"{item.get('severity')} | {item.get('rule_id')} | {item.get('object')}: {item.get('detail')}\nРекомендация: {item.get('recommendation')}")
    document.add_heading("Неразрешённые связи", level=1)
    for item in bundle.get("unresolved_relationships", []):
        document.add_paragraph(f"{item.get('id')} | {item.get('locator')} | {item.get('question')}\nИсточник: {item.get('source_id')}\nЗапись: {item.get('raw_reference')}")
    if claims_validation:
        document.add_heading("Claims Validator / release gate", level=1)
        document.add_paragraph(f"Статус: {claims_validation.get('status')}; доверенных проверяющих: {claims_validation.get('trusted_reviewer_count', 0)}; аттестаций: {claims_validation.get('attestations_supplied', 0)}.")
        from collections import Counter
        regulatory = claims_validation.get("regulatory") or {}
        counts = Counter(row.get("decision") for row in regulatory.get("claims", []))
        document.add_paragraph("Решения по пунктам: " + "; ".join(f"{k}: {v}" for k, v in counts.items()))
        grouped = {}
        for row in regulatory.get("review_report", []):
            key = (row.get("rule_id"), row.get("decision"), row.get("reason"))
            grouped.setdefault(key, set()).add(str(row.get("target_id")))
        table = document.add_table(rows=1, cols=4); table.style = "Table Grid"
        for cell, title in zip(table.rows[0].cells, ("Правило", "Решение", "Причина", "Объекты")): cell.text = title
        for (rule, decision, reason), targets in grouped.items():
            cells = table.add_row().cells
            for cell, value in zip(cells, (rule, decision, reason, ", ".join(sorted(targets)))): cell.text = str(value)
        document.add_paragraph("Полный журнал, включая зависимости и все аттестации: claims_validation.json. Предложения по композиции и применению: claims_sidecar.json.")
        document.add_paragraph(str(claims_validation.get('disclaimer') or "Internal gate only; not legal certification."))
    if consolidation:
        document.add_heading("Кандидаты объединения формул Маркуша", level=1)
        document.add_paragraph(f"Статус: {consolidation.get('status')}; CSPE изменён: {consolidation.get('core_modified')}; пригодность для Claims без одобрения: {consolidation.get('claim_eligible')}.")
        for item in consolidation.get('candidates', []):
            document.add_paragraph(f"{item.get('id')} | модели: {', '.join(item.get('source_model_ids') or [])} | соединения: {', '.join(item.get('covered_compound_ids') or [])} | точное восстановление: {item.get('validation', {}).get('exact_set_match')}.")
            figure_path = Path(item.get("figure_png") or "")
            if figure_path.is_file():
                document.add_picture(str(figure_path), width=Inches(4.5))
    if synthesis_organization:
        document.add_heading("Организация общих методик синтеза", level=1)
        stats = synthesis_organization.get('statistics') or {}
        for key, label in (("synthesis_records", "Записи синтеза"), ("stage_occurrences", "Стадии до объединения"), ("unique_shared_methods", "Общие методики"), ("deduplicated_occurrences", "Удалённые повторы")):
            document.add_paragraph(f"{label}: {stats.get(key, 0)}")
    if sar_report:
        document.add_heading("Описательный анализ связи структуры и активности", level=1)
        for assay_id, summary in (sar_report.get('assays') or {}).items():
            document.add_paragraph(f"{assay_id}: измерений {summary.get('measured_records')}; медиана {summary.get('median_nM')} нМ; минимум {summary.get('min_nM')} нМ; максимум {summary.get('max_nM')} нМ.")
        corr = sar_report.get('paired_assay_correlation') or {}
        document.add_paragraph(f"Корреляция Спирмена: {corr.get('rho')}; пар: {corr.get('n_paired_compounds')}. Не доказывает причинную связь.")
        for note in sar_report.get('limitations') or []:
            document.add_paragraph("Ограничение: " + str(note))
    if prior_art_report:
        document.add_heading("Аудит уровня техники", level=1)
        document.add_paragraph(f"Статус: {prior_art_report.get('status')}; локальных ссылок: {prior_art_report.get('local_reference_count')}; новизна/изобретательский уровень: {prior_art_report.get('novelty_and_inventive_step')}.")
        imported = prior_art_report.get("imported_results")
        if imported is not None:
            document.add_paragraph(f"Импортировано публикаций: {imported.get('unique_publications', 0)}. Источник: {imported.get('source')}. Запрос: {imported.get('query_or_reference')}.")
            for hit in imported.get("hits", []):
                document.add_paragraph(f"{hit['publication_id']} · публикация {hit.get('publication_date') or 'не указана'} · приоритет {hit.get('priority_date') or 'не указан'} · {hit.get('chronology')}.")
        else:
            document.add_paragraph("Результаты поиска по внешним патентным базам не приложены.")
        for item in (prior_art_report.get("model_recommendations") or {}).get("recommendations", []):
            document.add_paragraph(f"{item['publication_id']}, {item['locator']}. {item['next_step']}")
        for item in prior_art_report.get('local_references', []):
            document.add_paragraph(f"{item.get('patent_id')} | {item.get('locator')} | {item.get('relevance')} | {item.get('topic')}")
    document.add_heading("Исходные численные результаты (внутреннее использование)", level=1)
    table = document.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    for cell, label in zip(table.rows[0].cells, ("Compound", "Assay", "Endpoint", "Value", "Unit")):
        cell.text = label
    for item in data.get("results", []):
        row = table.add_row().cells
        for cell, value in zip(row, (item.get("compound_id"), item.get("assay_id"), item.get("endpoint"), item.get("value"), item.get("unit"))):
            cell.text = "—" if value is None else str(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    _table_layout(document)
    document.save(str(path))

def heading_texts(path: Path) -> list[str]:
    document = Document(str(path))
    return [paragraph.text for paragraph in document.paragraphs if paragraph.style and paragraph.style.name.startswith("Heading")]


def _markush_figures(slots: list[dict], figure_dir: Path, cspe_dir: Path | None, bundle: dict) -> list[tuple[Path, str]]:
    narrow = next(item for item in slots if item["slot"] == "conservative")
    by_id = {item["id"]: item for item in bundle["scientific_data"].get("compounds", [])}
    figures = []
    figure_dir.mkdir(parents=True, exist_ok=True)
    for index, model in enumerate(narrow["models"], start=1):
        picture = _one_figure(model, figure_dir, cspe_dir, index)
        if picture is None:
            continue
        labels_list = []
        for compound_id in model.get("covered_compound_ids") or []:
            compound = by_id.get(compound_id)
            if compound is None:
                continue
            original_ids = compound.get("original_ids") or []
            labels_list.append(str(original_ids[1]) if len(original_ids) > 1 else str(original_ids[0]))
        labels = ", ".join(sorted(set(labels_list), key=lambda value: int(value) if value.isdigit() else value))
        figures.append((picture, labels))
    return figures


def _one_figure(model: dict, figure_dir: Path, cspe_dir: Path | None, index: int) -> Path | None:
    figure_dir.mkdir(parents=True, exist_ok=True)
    dest = figure_dir / f"markush_{index}.png"
    if _write_scaffold(model, dest):
        if index == 1:
            shutil.copy(dest, figure_dir / "markush_conservative.png")
        return dest
    source = model.get("visualization_file")
    if source and cspe_dir is not None:
        png = (Path(cspe_dir) / source).with_suffix(".png")
        if png.is_file():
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
    place_cubane(molecule)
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
    place_cubane(molecule)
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
        place_cubane(molecule)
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
        place_cubane(molecule)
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
    place_cubane(molecule)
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


def _table_layout(document):
    for table in document.tables:
        for index, row in enumerate(table.rows):
            trpr = row._tr.get_or_add_trPr()
            trpr.append(OxmlElement("w:cantSplit"))
            if index == 0 and trpr.find(qn("w:tblHeader")) is None:
                trpr.append(OxmlElement("w:tblHeader"))
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    paragraph.paragraph_format.keep_with_next = False
                    paragraph.paragraph_format.keep_together = False
                    paragraph.paragraph_format.line_spacing = 1.05
                    paragraph.paragraph_format.space_after = Pt(3)
                    for run in paragraph.runs:
                        run.font.size = Pt(10)
