"""Build the participant 5 input bundle from CSPE, the activity table, and the lab notes."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import openpyxl
from rdkit import Chem

from patentbridge.config import ROLE4_DIR, PROMPTS_DIR, Settings, default_scheme
from patentbridge.markush_registry import build_slots
from patentbridge.notes import lcms_mass, proton_sum, read_docx, split_synthesis
from patentbridge.supplementary import (
    activity_category,
    load_supplementary,
)

if str(ROLE4_DIR) not in sys.path:
    sys.path.insert(0, str(ROLE4_DIR))

from build import check, categorize, extract_assays  # noqa: E402


ASSAYS = (
    ("usp1_enzymatic", "USP1_IC50_nM", "USP1 IC50", "BIOCHEMICAL", "USP1/UAF1"),
    ("cell_proliferation", "MDA_MB_436_IC50_nM", "MDA-MB-436 IC50", "CELLULAR", "MDA-MB-436"),
)
STATUS_TO_AVAILABILITY = {
    "measured": "PRESENT",
    "not_measured": "NOT_TESTED",
    "not_reported": "MISSING",
}


def load_activity_table(path: Path) -> dict[int, dict]:
    """Read a consolidated organizer table by header names, across workbook sheets."""

    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    table: dict[int, dict] = {}
    try:
        for sheet in book.worksheets:
            rows = list(sheet.iter_rows(values_only=True))
            header_at = None
            headers: list[str] = []
            for index, row in enumerate(rows[:15]):
                texts = [_cell_text(cell) for cell in row]
                joined = " ".join(texts)
                if any(token in joined for token in ("compound_no", "compound no", "соединени", "номер соединения", "№ соединения")):
                    header_at, headers = index, texts
                    break
            if header_at is None:
                continue
            number_col = _column(headers, ("compound_no", "compound no", "номер соединения", "№ соединения", "соединение", "id"))
            usp1_col = _column(headers, ("usp1_ic50_nm", "usp1", "usp1 ic50"))
            cell_col = _column(headers, ("mda_mb_436_ic50_nm", "mda-mb-436", "mda_mb_436", "436"))
            for row in rows[header_at + 1:]:
                if not row or number_col is None or number_col >= len(row):
                    continue
                number = _as_int(row[number_col])
                if number is None:
                    continue
                table[number] = {
                    "usp1": row[usp1_col] if usp1_col is not None and usp1_col < len(row) else None,
                    "cell": row[cell_col] if cell_col is not None and cell_col < len(row) else None,
                    "ism_code": _cell(row[_column(headers, ("ism_code", "idnumber"))])
                    if _column(headers, ("ism_code", "idnumber")) is not None
                    and _column(headers, ("ism_code", "idnumber")) < len(row) else None,
                }
    finally:
        book.close()
    return table


def _column(headers: list[str], aliases: tuple[str, ...]) -> int | None:
    for index, header in enumerate(headers):
        folded = _cell_text(header).replace(" ", "")
        for alias in aliases:
            if alias.replace(" ", "") in folded:
                return index
    return None


def _cell(value):
    return None if value is None else str(value).strip()


def build_bundle(cspe: dict, source_files: dict, settings: Settings, scheme: dict | None = None, provider=None, image_records=None) -> dict:
    scheme = scheme or default_scheme()
    bio_text = read_docx(source_files["bio"])
    synth_text = read_docx(source_files["synth"])
    sections = split_synthesis(synth_text)
    table = load_activity_table(source_files["xlsx"])
    role4_assays = _extract_scoped_assays(bio_text)
    supplemental = load_supplementary(source_files, Path(source_files["sdf"]), Path(source_files["xlsx"]))

    evidence = [_evidence(f"E-CODE-{number}", "SDF", f"Compound_No {number}", code, "REPORTED_STRUCTURE", "IDNUMBER crosswalk") for code, number in supplemental["code_crosswalk"].items()]
    compounds = []
    syntheses = []
    characterizations = []
    results = []
    unresolved = []
    role4_compounds = []
    role4_results = []
    model_procedures = []
    sdf_index = _sdf_index(Path(source_files["sdf"]))
    molecules = _select_molecules(cspe["molecules"], sdf_index["first"])

    for molecule in molecules:
        number = _number(molecule)
        if number is None:
            continue
        cid = f"C{number}"
        smiles = molecule["canonical_smiles"]
        from_user = _from_user(molecule)
        evidence_id = f"E-STRUCT-{number}"
        if from_user:
            evidence.append(
                _evidence(
                    evidence_id,
                    "USER",
                    f"Соединение {number}, картинка",
                    smiles,
                    "REPORTED_STRUCTURE",
                    "Пользователь проверил структуру",
                )
            )
        else:
            evidence.append(_evidence(evidence_id, "SDF", f"Compound_No {number}", smiles, "REPORTED_STRUCTURE", "RDKit canonical SMILES"))
        compounds.append(
            {
                "id": cid,
                "original_ids": [str(number)],
                "smiles": smiles,
                "identity": "CONFIRMED",
                "evidence_ids": [evidence_id],
            }
        )
        exact_mass = float(molecule.get("exact_mass") or 0)
        block = sections.get(number, "")
        mass = lcms_mass(block) if block else None
        mass_ok = mass is not None and abs(mass - (exact_mass + 1.0078)) <= 1.0
        described = bool(block) and mass_ok
        if block and not mass_ok:
            if mass is None:
                question = "В методике нет [M+H]+, поэтому она не подтверждает структуру."
            elif from_user:
                question = "Масса LC-MS не сходится с массой структуры, принятой по картинке."
            else:
                question = "Масса LC-MS не сходится с массой структуры из SDF."
            unresolved.append(
                _unresolved(
                    f"U-SYN-{number}",
                    "SYN",
                    f"Соединение {number}",
                    block[:500],
                    [cid],
                    question,
                )
            )
        elif block:
            procedure, procedure_source = _procedure_from_rules(block, provider)
            if procedure_source == "model":
                model_procedures.append(number)
            syn_evidence = f"E-SYN-{number}"
            evidence.append(_evidence(syn_evidence, "SYN", f"Соединение {number}", procedure, "EXPERIMENTAL", None))
            syntheses.append(
                {
                    "id": f"S{number}",
                    "compound_id": cid,
                    "procedure": procedure,
                    "execution": "PERFORMED",
                    "yield_percent": None,
                    "evidence_ids": [syn_evidence],
                }
            )
            if mass is not None:
                char_evidence = f"E-LCMS-{number}"
                evidence.append(_evidence(char_evidence, "SYN", f"Соединение {number} LC-MS", f"[M+H]+ {mass}", "EXPERIMENTAL", None))
                characterizations.append(
                    {
                        "id": f"CH-LCMS-{number}",
                        "compound_id": cid,
                        "method": "LC-MS",
                        "reported_result": f"[M+H]+ {mass}",
                        "evidence_ids": [char_evidence],
                    }
                )
            protons = proton_sum(block)
            if protons is not None:
                nmr_evidence = f"E-NMR-{number}"
                evidence.append(_evidence(nmr_evidence, "SYN", f"Соединение {number} 1H NMR", f"proton integral sum {protons}", "EXPERIMENTAL", None))
                characterizations.append(
                    {
                        "id": f"CH-NMR-{number}",
                        "compound_id": cid,
                        "method": "1H NMR",
                        "reported_result": f"sum of reported integrals {protons}",
                        "evidence_ids": [nmr_evidence],
                    }
                )
        role4_compounds.append(
            {
                "compound_id": number,
                "structure": {
                    "smiles": smiles,
                    "inchikey": molecule.get("inchikey"),
                    "provenance": {"source_id": "user-image" if from_user else "sdf-activity"},
                },
                "synthesis": {"described": described},
            }
        )
        sheet_row = table.get(number, {})
        for assay_id, field, label, _kind, _target in ASSAYS:
            raw = _sdf_value(molecule, field)
            excel_raw = sheet_row.get("usp1" if "USP1" in field else "cell")
            excel_value, unreadable = _parse_measurement(excel_raw)
            if unreadable:
                unresolved.append(
                    _unresolved(
                        f"U-XLS-{assay_id}-{number}",
                        "XLS",
                        f"compound {number} {label}",
                        str(excel_raw),
                        [cid],
                        "Число в Excel не прочитано. В бланк записано число из SDF, если оно есть.",
                    )
                )
                excel_value = None
            if excel_value is not None and raw is not None and abs(float(raw) - excel_value) > 0.05:
                unresolved.append(
                    _unresolved(
                        f"U-ACT-{assay_id}-{number}",
                        "XLS",
                        f"compound {number} {label}",
                        f"SDF {raw}; Excel {excel_value}",
                        [cid],
                        "Число в SDF и Excel различается. В бланк записано число из Excel.",
                    )
                )
                raw = excel_value
            elif excel_value is not None and raw is None:
                raw = excel_value
            # Empty cells are not proof that the assay was never performed.
            # Keep them as MISSING/NOT_REPORTED rather than NOT_TESTED.
            status = "measured" if raw is not None else "not_reported"
            category = activity_category(raw, scheme)
            result_evidence = f"E-ACT-{assay_id}-{number}"
            evidence.append(
                _evidence(
                    result_evidence,
                    "XLS" if excel_value is not None else "SDF",
                    f"compound {number} {label}",
                    "not reported" if raw is None else str(raw),
                    "EXPERIMENTAL",
                    None,
                )
            )
            results.append(
                {
                    "id": f"R-{assay_id}-{number}",
                    "compound_id": cid,
                    "assay_id": assay_id,
                    "measurement_id": None,
                    "endpoint": "IC50",
                    "value": raw,
                    "unit": "nM" if raw is not None else None,
                    "relation": "=" if raw is not None else None,
                    "category": category,
                    "availability": STATUS_TO_AVAILABILITY[status],
                    "evidence_ids": [result_evidence],
                }
            )
            role4_results.append(
                {
                    "compound_id": number,
                    "assay_id": assay_id,
                    "value": raw,
                    "unit": "nM" if raw is not None else None,
                    "operator": "=",
                    "category": category,
                    "status": status,
                    "n_replicates": None,
                    "concentration_range": None,
                    "control": None,
                    "provenance": {
                        "source_id": "xlsx-activity" if excel_value is not None or raw is None else "sdf-activity"
                    },
                }
            )

    present = {int(item["original_ids"][0]) for item in compounds}
    for item in sdf_index["missing"]:
        unresolved.append(
            _unresolved(
                f"U-NOID-{item['index']}",
                "SDF",
                f"record {item['index']}",
                item["smiles"] or "structure not readable",
                [],
                "У структуры нет Compound_No, поэтому она не связана с таблицей и записками.",
                record_type="COMPOUND",
            )
        )
    for item in sdf_index["duplicates"]:
        unresolved.append(
            _unresolved(
                f"U-DUP-{item['number']}-{item['index']}",
                "SDF",
                f"Compound_No {item['number']}",
                item["smiles"] or f"duplicate {item['number']}",
                [f"C{item['number']}"] if item["number"] in present else [],
                "Повторный Compound_No пропущен. В бланке оставлена первая структура с этим номером.",
                record_type="COMPOUND",
            )
        )
    for number in sorted(table):
        if number in present:
            continue
        row = table[number]
        unresolved.append(
            _unresolved(
                f"U-XLS-ROW-{number}",
                "XLS",
                f"compound {number}",
                f"USP1 {row.get('usp1')}; cell {row.get('cell')}",
                [],
                "Номер есть в Excel, но среди структур SDF с таким Compound_No его нет.",
                record_type="COMPOUND",
            )
        )
    note_mentions = dict(sections)
    for line in synth_text.splitlines():
        for match in re.finditer(r"(?i)\b(?:соединени[еяю]|образец|образц[ауе])\s*(?:№\s*)?(\d+)\b", line):
            note_mentions.setdefault(int(match[1]), line)
    for number in sorted(note_mentions):
        if number in present:
            continue
        unresolved.append(
            _unresolved(
                f"U-NOTE-{number}",
                "SYN",
                f"Соединение {number}",
                note_mentions[number][:500] or f"Соединение {number}",
                [],
                "В записке есть номер, которого нет среди структур SDF.",
                record_type="SYNTHESIS",
            )
        )

    _assign_patent_numbers(compounds, evidence)
    known_ids = {item["id"] for item in compounds}
    for image in image_records or []:
        number = image.get("compound_number")
        if number is None:
            continue
        evidence_id = f"E-IMG-{number}"
        evidence.append(
            _evidence(
                evidence_id,
                "XLS",
                image.get("locator") or f"compound {number} image",
                f"structure image compound {number}; {image.get('recognition') or 'OCSR_NOT_CONFIGURED'}",
                "REPORTED_STRUCTURE",
                image.get("recognition") or "OCSR_NOT_CONFIGURED",
            )
        )
        if image.get("unresolved"):
            unresolved.append(
                _unresolved(
                    f"U-IMG-{number}",
                    "XLS",
                    image.get("locator") or f"compound {number} image",
                    image.get("conflict") or "Граф с картинки не принят. В бланке оставлен граф SDF.",
                    [f"C{number}"] if f"C{number}" in known_ids else [],
                    "Картинка не заменяет подтверждённый граф SDF.",
                    record_type="COMPOUND",
                )
            )

    assays = []
    for assay_id, _field, label, kind, target in ASSAYS:
        source = next(item for item in role4_assays if item["assay_id"] == assay_id)
        parameter_text = "; ".join(
            f"{key}={value.get('value')}" for key, value in (source.get("parameters") or {}).items()
        )
        assay_procedure = _assay_procedure(bio_text, assay_id) or parameter_text or None
        evidence_id = f"E-ASSAY-{assay_id}"
        evidence.append(_evidence(evidence_id, "BIO", label, assay_procedure or label, "EXPERIMENTAL", None))
        assays.append(
            {
                "id": assay_id,
                "type": kind,
                "model": target,
                "target": target,
                "procedure": assay_procedure,
                "endpoint": "IC50",
                "replicates": None,
                "evidence_ids": [evidence_id],
            }
        )

    # Optional organizer package: hERG and PK are normalized into the same
    # evidence graph. Exact IC50 values remain private in bundle.json; the
    # publication layer emits only the instructed activity categories.
    source_ids = {item["id"] for item in _bundle_sources(source_files, molecules)}
    compound_ids = {item["id"] for item in compounds}
    if supplemental["herg_method"] or supplemental["herg"]:
        evidence_id = "E-ASSAY-herg"
        method_text = supplemental["herg_method"] or "Методика hERG в представленном пакете отсутствует."
        if supplemental["herg_controls"]:
            control_text = "; ".join(f"{item['sample']} — {item['value']:g} {item['unit']}" for item in supplemental["herg_controls"])
            method_text = method_text.rstrip() + "\nКонтрольные соединения: " + control_text + "."
        evidence.append(_evidence(evidence_id, "HERG_METHOD" if "HERG_METHOD" in source_ids else "BIO", "hERG, методика", method_text, "EXPERIMENTAL", None))
        assays.append({
            "id": "herg", "type": "OTHER", "model": "hERG-HEK", "target": "hERG",
            "procedure": method_text, "endpoint": "IC50", "replicates": None,
            "evidence_ids": [evidence_id],
        })
        for number, item in sorted(supplemental["herg"].items()):
            cid = f"C{number}"
            if cid not in compound_ids:
                continue
            result_evidence = f"E-ACT-herg-{number}"
            evidence.append(_evidence(result_evidence, "HERG_XLS", f"соединение {number}, hERG", str(item["value"]), "EXPERIMENTAL", "Категория рассчитана по шкале руководителя проекта"))
            results.append({
                "id": f"R-herg-{number}", "compound_id": cid, "assay_id": "herg",
                "measurement_id": None, "endpoint": "IC50", "value": item["value"],
                "unit": "µM", "relation": "=", "category": item["category"],
                "availability": "PRESENT", "evidence_ids": [result_evidence],
            })

    if supplemental["pk_method"] or supplemental["pk"]:
        evidence_id = "E-ASSAY-pk_oral_rat"
        method_text = supplemental["pk_method"] or "Методика фармакокинетического исследования в представленном пакете отсутствует."
        evidence.append(_evidence(evidence_id, "PK_METHOD" if "PK_METHOD" in source_ids else "BIO", "PK, методика", method_text, "EXPERIMENTAL", None))
        assays.append({
            "id": "pk_oral_rat", "type": "OTHER", "model": "крысы", "target": "фармакокинетика",
            "procedure": method_text, "endpoint": "PK parameters", "replicates": None,
            "evidence_ids": [evidence_id],
        })
        pk_fields = (
            ("dose_mg_kg", "Доза", "mg/kg"),
            ("cmax", "Cmax", "ng/mL"),
            ("half_life", "T1/2", "h"),
            ("auc_0_24", "AUC0–24", "ng·h/mL"),
            ("brain_plasma_ratio", "Отношение мозг/плазма через 4 ч", "mL/g"),
        )
        for number, item in sorted(supplemental["pk"].items()):
            cid = f"C{number}"
            if cid not in compound_ids:
                continue
            for key, endpoint, unit in pk_fields:
                value = item.get(key)
                if value is None:
                    continue
                result_evidence = f"E-PK-{key}-{number}"
                evidence.append(_evidence(result_evidence, "PK_XLS", f"соединение {number}, {endpoint}", f"{value} {unit}", "EXPERIMENTAL", None))
                results.append({
                    "id": f"R-pk-{key}-{number}", "compound_id": cid, "assay_id": "pk_oral_rat",
                    "measurement_id": None, "endpoint": endpoint, "value": value,
                    "unit": unit, "relation": "=", "category": None,
                    "availability": "PRESENT", "evidence_ids": [result_evidence],
                })

    if supplemental["lcms_method"]:
        evidence_id = "E-ASSAY-lcms"
        evidence.append(_evidence(evidence_id, "LCMS_METHOD", "LC-MS, общая методика", supplemental["lcms_method"], "EXPERIMENTAL", None))
        assays.append({
            "id": "lcms_characterization", "type": "OTHER", "model": "Shimadzu LC-MS2020",
            "target": "аналитическая характеристика", "procedure": supplemental["lcms_method"],
            "endpoint": "LC-MS", "replicates": None, "evidence_ids": [evidence_id],
        })

    if supplemental["project_brief"]:
        evidence.append(_evidence("E-PROJECT-BRIEF", "PROJECT", "Указания руководителя проекта", supplemental["project_brief"], "UNKNOWN", None))

    slot_reports = build_slots(
        cspe["models"],
        cspe["molecules"],
        cspe.get("mcs") or [],
        classes_path=settings.classes_path,
        clusters=cspe.get("clusters") or [],
    )
    conservative = next(item for item in slot_reports if item["slot"] == "conservative")
    markush_records = []
    for model in conservative["models"]:
        evidence_id = f"E-{model['id']}"
        evidence.append(_evidence(evidence_id, "SDF", model["cluster_id"], model["representation"][:500], "CALCULATED", "CSPE conservative Markush"))
        markush_records.append(
            {
                "id": model["id"],
                "representation": model["representation"],
                "covered_compound_ids": model["covered_compound_ids"],
                "approval": "DRAFT",
                "evidence_ids": [evidence_id],
            }
        )

    rules = json.loads((ROLE4_DIR / "rules.json").read_text(encoding="utf-8"))
    role4_dataset = {
        "assays": role4_assays,
        "parameter_dictionary": {},
        "compounds": role4_compounds,
        "results": role4_results,
        "activity_classification": scheme,
    }
    # The rule module expects the same parameter dictionary it ships with.
    from build import PARAMETER_DICTIONARY  # noqa: E402

    role4_dataset["parameter_dictionary"] = PARAMETER_DICTIONARY
    findings = _scope_protocol_findings(check(role4_dataset, rules), bio_text)
    issues = [_issue(index, item) for index, item in enumerate(findings, start=1)]

    evidence.append(_evidence("E-ACTIVITY-SCHEME", "XLS", "Схема классификации активности", json.dumps(scheme, ensure_ascii=False), "CALCULATED", "User-selected classification scheme"))
    snapshot = json.dumps(
        {"compounds": [item["id"] for item in compounds], "results": [item["id"] for item in results]},
        ensure_ascii=False,
        sort_keys=True,
    )
    bundle = {
        "project_id": "USP1",
        "generation_id": "USP1-RUN",
        "jurisdiction": "RU",
        "language": "ru",
        "generation_mode": "FULL",
        "assistance_mode": "ASSISTED",
        "selected_markush_id": None,
        "markush_handoff": None,
        "scientific_data": {
            "schema_version": "0.1.0",
            "project_id": "USP1",
            "dataset_kind": "REAL",
            "sources": _bundle_sources(source_files, molecules),
            "evidence": evidence,
            "compounds": compounds,
            "markush": markush_records,
            "syntheses": syntheses,
            "characterizations": characterizations,
            "assays": assays,
            "results": results,
            "assertions": [],
            "gaps": [],
        },
        "unresolved_relationships": unresolved,
        "task_context": {
            "sections": ["SUMMARY", "DETAILED_DESCRIPTION", "EXAMPLES", "CLAIMS"],
            "technical_problem": None,
            "technical_problem_evidence_ids": [],
            "technical_result": None,
            "technical_result_evidence_ids": [],
            "approved_medical_use": None,
            "medical_use_evidence_ids": [],
            "medical_use_policy": "PROJECT_DOCUMENTS_ONLY",
            "user_instructions": _project_instructions(supplemental["project_brief"]),
            "external_sources_allowed": False,
            "output_pair": ["PATENT_DRAFT", "SCIENTIFIC_REVIEW"],
        },
        "run_policy": {
            "max_correction_attempts": 1,
            "retry_after_policy": None,
            "trusted_reviewers": [],
            "allow_reference_patents_for_style_only": True,
        },
        "run_metadata": {
            "prompt_pack_version": "0.2.0",
            "input_snapshot_id": "usp1-" + hashlib.sha256(snapshot.encode("utf-8")).hexdigest()[:16],
            "input_snapshot_hash": hashlib.sha256(snapshot.encode("utf-8")).hexdigest(),
            "model_provider": settings.provider,
            "model_name": settings.model,
            "temperature": settings.temperature,
            "created_at": datetime.now(timezone.utc).isoformat(),
        },
        "planning_result": None,
        "prior_sections": {},
        "validation_feedback": issues,
        "retry_state": None,
    }
    selection_error = apply_markush_choice(bundle, slot_reports, settings)
    return {
        "bundle": bundle,
        "markush_slots": slot_reports,
        "findings": findings,
        "role4_dataset": role4_dataset,
        "model_procedures": model_procedures,
        "selection_error": selection_error,
    }


def _from_user(molecule: dict) -> bool:
    return any(source.get("source_format") == "user" for source in molecule.get("sources") or [])


def _bundle_sources(source_files: dict, molecules: list[dict]) -> list[dict]:
    sdf_source = source_files.get("sdf_original") or source_files["sdf"]
    sources = [
        {"id": "SDF", "filename": Path(sdf_source).name, "language": "EN", "role": "PROJECT_DATA"},
        {"id": "XLS", "filename": source_files["xlsx"].name, "language": "RU", "role": "PROJECT_DATA"},
        {"id": "BIO", "filename": source_files["bio"].name, "language": "RU", "role": "PROJECT_DATA"},
        {"id": "SYN", "filename": source_files["synth"].name, "language": "RU", "role": "PROJECT_DATA"},
    ]
    optional = (
        ("herg_xlsx", "HERG_XLS", "EN"),
        ("herg_docx", "HERG_METHOD", "RU"),
        ("pk_xlsx", "PK_XLS", "EN"),
        ("pk_docx", "PK_METHOD", "RU"),
        ("lcms_docx", "LCMS_METHOD", "RU"),
        ("project_brief", "PROJECT", "RU"),
    )
    for key, source_id, language in optional:
        path = source_files.get(key)
        if path and Path(path).is_file():
            sources.append({"id": source_id, "filename": Path(path).name, "language": language, "role": "PROJECT_DATA"})
    if any(_from_user(molecule) for molecule in molecules):
        sources.append({"id": "USER", "filename": "проверенная картинка", "language": "ru", "role": "PROJECT_DATA"})
    return sources


def _project_instructions(text: str) -> list[str]:
    if not text:
        return []
    return [
        "Проектное назначение: ингибиторы USP1, фармацевтические композиции и применение при онкологических заболеваниях, прежде всего связанных с нарушениями репарации ДНК. Это указание руководителя проекта, а не доказательство клинической эффективности.",
        "В публичной заявке не раскрывать внутренние коды ISM и точные IC50 для USP1, MDA-MB-436 и hERG; для hERG использовать категории, для PK допустимы численные значения с единицами.",
        "Химические примеры нумеровать последовательно с 1.",
    ]


def _assign_patent_numbers(compounds: list[dict], evidence: list[dict]) -> None:
    """Keep the laboratory Compound_No and add a gap-free patent number 1…N for structures that have a graph."""

    compounds.sort(key=lambda item: int(item["original_ids"][0]))
    for index, compound in enumerate(compounds, start=1):
        lab = str(compound["original_ids"][0])
        patent = str(index)
        if patent != lab and patent not in compound["original_ids"]:
            compound["original_ids"] = [lab, patent]
        evidence_id = f"E-NUM-{lab}"
        evidence.append(
            _evidence(
                evidence_id,
                "SDF",
                f"Compound_No {lab}",
                f"лабораторный номер {lab}, патентный номер {patent}",
                "CALCULATED",
                None,
            )
        )
        if evidence_id not in compound["evidence_ids"]:
            compound["evidence_ids"].append(evidence_id)



# Alternative wording in the expert notebook. Match only the relevant source
# procedure, never the other assay or the patent literature.
_PROTOCOL_PATTERNS = {
    "usp1_enzymatic": {
        "protein_source": r"USP1/UAF1 человеческий, рекомбинантный[^.]*\.",
        "protein_concentration": r"белок\s+\d+(?:[,.]\d+)?\s*нМ",
        "buffer": r"Буфер\s+модиф\.\s+HEPES",
        "preincubation": r"соединение или растворитель с белком,\s*\d+\s*мин[^.]*",
        "substrate_concentration": r"субстрат\s+\d+(?:[,.]\d+)?\s*нМ",
        "readout": r"кинетическое считывание|наклон кривой флуоресценции",
        "wavelengths": r"Каналы\s+\d+\s*/\s*\d+\s*нм",
        "reference_compound": r"ML-323\s*[—–-]\s*референс|Референс тот же,\s*ML-323",
        "fit_model": r"нелинейной регрессией в Prism\s*\(GraphPad\)",
    },
    "cell_proliferation": {
        "medium": r"L-15\s*\(Leibovitz\)",
        "supplements": r"добавки:\s*FBS\s*\d+%,\s*инсулин[^.]+",
        "atmosphere": r"\d+\s*°C,\s*\d+%\s*CO[₂2],\s*влажн\w*",
        "plate_format": r"Планшеты\s+\d+\s+лунки",
        "seeding_time": r"\(\d+\s*ч\)\s*на прикрепление",
        "dosing_device": r"добавляли соединения через ECHO",
        "exposure_time": r"Инкубировали\s+\d+\s+суток",
        "viability_reagent": r"CellTiter-Glo Luminescent Cell Viability Assay,\s*Promega\s*G7573",
        "instrument": r"считывание люминесценции на EnVision",
        "mixing_speed": r"орбитальный шейкер[^.]*?\d+\s*g",
    },
}


def _extract_scoped_assays(bio_text):
    rows = []
    for assay in extract_assays(""):
        aid = assay["assay_id"]
        procedure = _assay_procedure(bio_text, aid)
        # Older notes have no explicit headers: keep original parser behavior.
        source = procedure or bio_text
        parsed = next(row for row in extract_assays(source) if row["assay_id"] == aid)
        if procedure:
            for key, pattern in _PROTOCOL_PATTERNS.get(aid, {}).items():
                if key in parsed["parameters"]:
                    continue
                match = re.search(pattern, procedure, re.IGNORECASE)
                if match:
                    quote = match.group(0)
                    parsed["parameters"][key] = {"value": quote, "label": key,
                        "provenance": {"source_id": "bio-doc", "quote": quote,
                                       "extracted_by": "scoped_protocol_rule"}}
        rows.append(parsed)
    return rows

def _scope_protocol_findings(findings: list[dict], bio_text: str) -> list[dict]:
    """R13 cites WO 2023/083285. It stays when the note retells that cell-assay step, and drops on another journal."""

    for item in findings:
        if item.get("rule_id") == "R07" and "cell_proliferation" in str(item.get("object")):
            item["recommendation"] = "Уточнить референсное соединение клеточного теста и контроль растворителя; привести данные контроля из того же эксперимента."
    if re.search(r"орбитальн\w*\s+шейкер|WO\s*2023/083285|400\s*g", bio_text, re.IGNORECASE):
        return findings
    return [item for item in findings if item.get("rule_id") != "R13"]


def _assay_procedure(text: str, assay_id: str) -> str:
    """Keep the source method narrative instead of reducing it to key=value pairs."""
    if assay_id == "usp1_enzymatic":
        start = text.find("Белок / реактивы:")
        end = text.find("Биология/MDA-MB-436.xlsx")
        if start >= 0:
            return text[start:end if end > start else len(text)].strip()
    if assay_id == "cell_proliferation":
        start = text.find("Культура:")
        end = text.find("Нормализованное извлечение параметров")
        if start >= 0:
            return text[start:end if end > start else len(text)].strip()
    return ""


def apply_markush_choice(bundle: dict, slots: list[dict], settings: Settings) -> str | None:
    """Select a narrow model; approve it only after an explicit approval flag.

    ``markush_id`` is a selection, not an approval. ``approve_markush`` is the
    separate human action that changes the source record to APPROVED.
    """
    if not settings.approve_markush and not settings.markush_id:
        return None
    conservative = next(item for item in slots if item["slot"] == "conservative")
    models = list(conservative.get("models") or [])
    records = {item["id"]: item for item in bundle["scientific_data"]["markush"]}
    if settings.markush_id:
        model = next((item for item in models if item["id"] == settings.markush_id), None)
        if model is None or model["id"] not in records:
            return f"Формула {settings.markush_id} не найдена среди узких моделей этого прогона."
    elif len(models) == 1:
        model = models[0]
    elif not models:
        return "Узкая формула не выбрана: в прогоне нет модели, которую можно выбрать."
    else:
        names = ", ".join(item["id"] for item in models)
        return f"Укажите markush_id: узких формул больше одной ({names})."

    record = records[model["id"]]
    if settings.approve_markush:
        record["approval"] = "APPROVED"
        approval = "APPROVED"
    else:
        approval = record.get("approval") or "DRAFT_REQUIRES_EXPERT_REVIEW"

    variables = {}
    for key in ("r_variants", "x_variants", "y_variants"):
        values = []
        for value in (model.get(key) or {}).values():
            text = str(value)
            if text and text not in values:
                values.append(text)
        if values:
            variables[key] = values

    bundle["selected_markush_id"] = model["id"]
    if not settings.approve_markush:
        # Selection is retained for review, but no approved handoff is emitted.
        # The role-5 contract intentionally treats this as a planning gap.
        bundle["markush_handoff"] = None
        return None

    bundle["markush_handoff"] = {
        "markush_id": model["id"],
        "approval": "APPROVED",
        "selected_by_user": True,
        "mode": "FINITE_INDEPENDENT",
        "representation": record["representation"],
        "variables": variables,
        "covered_compound_ids": list(record["covered_compound_ids"]),
        "evidence_ids": list(record["evidence_ids"]),
        "constraints": [
            {
                "constraint_id": "observed-only",
                "description": "Пункт покрывает только структуры, которые формула собирает обратно. Новые заместители не входят.",
                "machine_expression": "exact_set_match",
                "evidence_ids": list(record["evidence_ids"]),
            }
        ],
    }
    return None


def validate_with_role5(bundle: dict) -> list[str]:
    if str(PROMPTS_DIR) not in sys.path:
        sys.path.insert(0, str(PROMPTS_DIR))
    from pipeline.validate_bundle import validate_bundle

    return validate_bundle(bundle, PROMPTS_DIR)


def discover_inputs(folder: Path) -> dict[str, Path]:
    folder = Path(folder)
    files = [path for path in folder.rglob("*") if path.is_file() and "vendor" not in path.parts]
    sdf_files = [path for path in files if path.suffix.lower() == ".sdf"]
    sdf = _prefer(sdf_files, ("activity", "structures", "структуры"))
    xlsx_files = [path for path in files if path.suffix.lower() == ".xlsx"]
    xlsx = _prefer(xlsx_files, ("activity", "актив", "insilico_usp1"))
    bio = _prefer([path for path in files if path.suffix.lower() == ".docx"], ("записка биолога", "биолог"))
    synth = _prefer([path for path in files if path.suffix.lower() == ".docx"], ("записка синтетика", "синтет"))
    missing = [name for name, path in {"sdf": sdf, "xlsx": xlsx, "bio": bio, "synth": synth}.items() if path is None]
    if missing:
        raise FileNotFoundError(f"В папке {folder} нет файлов: {', '.join(missing)}")
    sources = {"sdf": sdf, "xlsx": xlsx, "bio": bio, "synth": synth}
    sources.update(discover_supplementary_inputs(folder))
    return sources


def discover_supplementary_inputs(folder: Path) -> dict[str, Path]:
    folder = Path(folder)
    files = [path for path in folder.rglob("*") if path.is_file() and "vendor" not in path.parts]
    optional = {
        "herg_xlsx": (".xlsx", ("herg",)),
        "herg_docx": (".docx", ("herg",)),
        "pk_xlsx": (".xlsx", ("pk_результат", "pk results", "pk_results")),
        "pk_docx": (".docx", ("pk_метод", "pk method", "pk_")),
        "lcms_docx": (".docx", ("lcms", "lc-ms")),
        "project_brief": (".docx", ("руководитель проекта", "project brief")),
    }
    found = {}
    for key, (suffix, needles) in optional.items():
        matches = [path for path in files if path.suffix.lower() == suffix and any(n in path.name.lower() for n in needles)]
        if matches:
            found[key] = sorted(matches, key=lambda p: (len(p.parts), p.name.lower()))[0]
    return found


def _first(folder: Path, pattern: str) -> Path | None:
    matches = sorted(path for path in folder.rglob(pattern) if path.is_file() and "vendor" not in path.parts)
    return matches[0] if matches else None


def _doc(folder: Path, needle: str) -> Path | None:
    for path in sorted(folder.rglob("*.docx")):
        if needle in path.name.lower():
            return path
    return None


def _prefer(paths: list[Path], needles: tuple[str, ...]) -> Path | None:
    if not paths:
        return None
    ranked = []
    for path in paths:
        name = path.name.lower()
        rank = next((index for index, needle in enumerate(needles) if needle in name), len(needles))
        ranked.append((rank, len(path.parts), name, path))
    return min(ranked)[-1]


def _cell_text(value) -> str:
    if value is None:
        return ""
    return str(value).replace("\n", " ").strip().lower()


def _as_int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value == int(value):
        return int(value)
    if isinstance(value, str) and re.fullmatch(r"\d+", value.strip()):
        return int(value.strip())
    return None


def _parse_measurement(value):
    """Return (number, unreadable). Empty and explicit not-measured tokens are empty, not errors."""

    if value is None or value == "":
        return None, False
    if isinstance(value, bool):
        return None, True
    if isinstance(value, (int, float)):
        return float(value), False
    text = str(value).strip()
    if text.lower() in {"н/д", "n/a", "na", "nd", "-", "—", "нет", "not measured", "none"}:
        return None, False
    try:
        return float(text.replace(",", ".")), False
    except ValueError:
        return None, True


def _sdf_index(path: Path) -> dict:
    """First structure for each Compound_No, plus records that cannot be joined."""

    supplier = Chem.SDMolSupplier(str(path), removeHs=True)
    first = {}
    missing = []
    duplicates = []
    seen = set()
    for index, mol in enumerate(supplier, start=1):
        if mol is None:
            missing.append({"index": index, "smiles": ""})
            continue
        try:
            smiles = Chem.MolToSmiles(mol, isomericSmiles=True)
        except Exception:
            smiles = ""
        raw = mol.GetProp("Compound_No") if mol.HasProp("Compound_No") else ""
        number = _as_int(str(raw).strip()) if str(raw).strip() else None
        if number is None:
            missing.append({"index": index, "smiles": smiles})
            continue
        try:
            inchikey = Chem.MolToInchiKey(mol)
        except Exception:
            inchikey = ""
        if number in seen:
            duplicates.append({"index": index, "number": number, "smiles": smiles})
            continue
        seen.add(number)
        first[number] = {"inchikey": inchikey, "smiles": smiles}
    return {"first": first, "missing": missing, "duplicates": duplicates}


def _select_molecules(molecules: list[dict], first: dict) -> list[dict]:
    grouped = {}
    for molecule in molecules:
        number = _number(molecule)
        if number is None:
            continue
        grouped.setdefault(number, []).append(molecule)
    chosen = []
    for number in sorted(grouped):
        group = grouped[number]
        wanted = first.get(number) or {}
        match = None
        if wanted.get("inchikey"):
            match = next((item for item in group if item.get("inchikey") == wanted["inchikey"]), None)
        if match is None and wanted.get("smiles"):
            match = next((item for item in group if item.get("canonical_smiles") == wanted["smiles"]), None)
        chosen.append(match or group[0])
    return chosen


def _number(molecule: dict) -> int | None:
    for source in molecule.get("sources") or []:
        props = ((source.get("metadata") or {}).get("original_properties") or {})
        raw = props.get("Compound_No")
        if raw not in (None, ""):
            return int(str(raw).strip())
    return None


def _sdf_value(molecule: dict, field: str):
    for source in molecule.get("sources") or []:
        props = ((source.get("metadata") or {}).get("original_properties") or {})
        raw = props.get(field)
        if raw not in (None, ""):
            return float(str(raw).replace(",", "."))
    return None


def _evidence(evidence_id, source_id, locator, text, kind, transformation):
    return {
        "id": evidence_id,
        "source_id": source_id,
        "locator": locator,
        "original_text": text,
        "verification": "VERIFIED",
        "readability": "PASS",
        "kind": kind,
        "transformation": transformation,
    }


def _issue(index: int, finding: dict) -> dict:
    severity = {"blocking": "BLOCK", "major": "REVIEW", "minor": "WARN"}.get(finding.get("severity"), "REVIEW")
    return {
        "issue_id": f"F{index:03d}",
        "severity": severity,
        "status": "OPEN",
        "description": f"{finding.get('rule_id')} {finding.get('object')}: {finding.get('detail')}",
        "required_action": finding.get("recommendation") or "Проверить запись до подачи текста.",
    }


def _unresolved(item_id, source_id, locator, text, candidates, question, record_type=None):
    return {
        "id": item_id,
        "record_type": record_type or ("SYNTHESIS" if item_id.startswith("U-SYN") else "RESULT"),
        "source_id": source_id,
        "locator": locator,
        "evidence_ids": [],
        "candidate_entity_ids": candidates,
        "relationship_status": "UNRESOLVED",
        "raw_reference": text,
        "question": question,
    }


def _procedure_from_rules(block: str, provider) -> tuple[str, str]:
    # Preserve the complete experimental record. Model compression previously
    # dropped analytical details and occasionally introduced reaction names.
    # Readability is handled in the DOCX renderer; no source text is truncated.
    return block.strip(), "source"


def _new_numbers(answer: str, source: str) -> bool:
    source_numbers = set(re.findall(r"\d+(?:[,.]\d+)?", source))
    for number in re.findall(r"\d+(?:[,.]\d+)?", answer):
        if number not in source_numbers and number.replace(".", ",") not in source_numbers:
            return True
    return False
