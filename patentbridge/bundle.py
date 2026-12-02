"""Build the participant 5 input bundle from CSPE, the activity table, and the lab notes."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import openpyxl

from patentbridge.config import ROLE4_DIR, PROMPTS_DIR, Settings, default_scheme
from patentbridge.markush_registry import build_slots
from patentbridge.notes import lcms_mass, proton_sum, read_docx, split_synthesis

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
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    sheet = book.active
    rows = list(sheet.iter_rows(min_row=4, values_only=True))
    table = {}
    for row in rows:
        if not row or row[0] is None:
            continue
        number = int(row[0])
        table[number] = {"usp1": row[2], "cell": row[3]}
    return table


def build_bundle(cspe: dict, source_files: dict, settings: Settings, scheme: dict | None = None, provider=None, image_records=None) -> dict:
    scheme = scheme or default_scheme()
    molecules = sorted(cspe["molecules"], key=lambda item: _number(item) or 10**9)
    bio_text = read_docx(source_files["bio"])
    synth_text = read_docx(source_files["synth"])
    sections = split_synthesis(synth_text)
    table = load_activity_table(source_files["xlsx"])
    role4_assays = extract_assays(bio_text)

    evidence = []
    compounds = []
    syntheses = []
    characterizations = []
    results = []
    unresolved = []
    role4_compounds = []
    role4_results = []
    model_procedures = []

    for molecule in molecules:
        number = _number(molecule)
        if number is None:
            continue
        cid = f"C{number}"
        smiles = molecule["canonical_smiles"]
        evidence_id = f"E-STRUCT-{number}"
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
        mass_ok = mass is None or abs(mass - (exact_mass + 1.0078)) <= 1.0
        described = bool(block) and mass_ok
        if block and not mass_ok:
            unresolved.append(
                _unresolved(
                    f"U-SYN-{number}",
                    "SYN",
                    f"Соединение {number}",
                    block[:500],
                    [cid],
                    "Масса LC-MS не сходится с массой структуры из SDF.",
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
                "structure": {"smiles": smiles, "inchikey": molecule.get("inchikey"), "provenance": {"source_id": "sdf-activity"}},
                "synthesis": {"described": described},
            }
        )
        sheet_row = table.get(number, {})
        for assay_id, field, label, _kind, _target in ASSAYS:
            raw = _sdf_value(molecule, field)
            excel_value = sheet_row.get("usp1" if "USP1" in field else "cell")
            if raw is not None and excel_value is not None and abs(float(raw) - float(excel_value)) > 0.05:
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
                raw = float(excel_value)
            status = "measured" if raw is not None else "not_measured"
            category = categorize(raw, scheme) if raw is not None else None
            result_evidence = f"E-ACT-{assay_id}-{number}"
            evidence.append(
                _evidence(
                    result_evidence,
                    "XLS" if excel_value is not None else "SDF",
                    f"compound {number} {label}",
                    "not measured" if raw is None else str(raw),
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
                    [f"C{number}"],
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
        evidence_id = f"E-ASSAY-{assay_id}"
        evidence.append(_evidence(evidence_id, "BIO", label, parameter_text or label, "EXPERIMENTAL", None))
        assays.append(
            {
                "id": assay_id,
                "type": kind,
                "model": target,
                "target": target,
                "procedure": parameter_text or None,
                "endpoint": "IC50",
                "replicates": None,
                "evidence_ids": [evidence_id],
            }
        )

    slot_reports = build_slots(cspe["models"], cspe["molecules"], cspe.get("mcs") or [])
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
    findings = check(role4_dataset, rules)
    issues = [_issue(index, item) for index, item in enumerate(findings, start=1)]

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
            "sources": [
                {"id": "SDF", "filename": source_files["sdf"].name, "language": "EN", "role": "PROJECT_DATA"},
                {"id": "XLS", "filename": source_files["xlsx"].name, "language": "RU", "role": "PROJECT_DATA"},
                {"id": "BIO", "filename": source_files["bio"].name, "language": "RU", "role": "PROJECT_DATA"},
                {"id": "SYN", "filename": source_files["synth"].name, "language": "RU", "role": "PROJECT_DATA"},
            ],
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
            "user_instructions": [],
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
            "input_snapshot_id": "usp1-official-15",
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
    return {
        "bundle": bundle,
        "markush_slots": slot_reports,
        "findings": findings,
        "role4_dataset": role4_dataset,
        "model_procedures": model_procedures,
    }


def validate_with_role5(bundle: dict) -> list[str]:
    if str(PROMPTS_DIR) not in sys.path:
        sys.path.insert(0, str(PROMPTS_DIR))
    from pipeline.validate_bundle import validate_bundle

    return validate_bundle(bundle, PROMPTS_DIR)


def discover_inputs(folder: Path) -> dict[str, Path]:
    sdf = _first(folder, "*activity*.sdf") or _first(folder, "*.sdf")
    xlsx = _first(folder, "*.xlsx")
    bio = _doc(folder, "биолог")
    synth = _doc(folder, "синтет")
    missing = [name for name, path in {"sdf": sdf, "xlsx": xlsx, "bio": bio, "synth": synth}.items() if path is None]
    if missing:
        raise FileNotFoundError(f"В папке {folder} нет файлов: {', '.join(missing)}")
    return {"sdf": sdf, "xlsx": xlsx, "bio": bio, "synth": synth}


def _first(folder: Path, pattern: str) -> Path | None:
    matches = sorted(path for path in folder.glob(pattern) if path.is_file() and "vendor" not in path.parts)
    return matches[0] if matches else None


def _doc(folder: Path, needle: str) -> Path | None:
    for path in sorted(folder.glob("*.docx")):
        if needle in path.name.lower():
            return path
    return None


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
    text = re.sub(r"\s+", " ", block).strip()
    if provider is None:
        return text[:4000], "rules"
    system = "Сожми методику до одного абзаца. Не добавляй числа и реагенты, которых нет в тексте."
    answer = provider.complete(system, text[:4000])
    if not answer or _new_numbers(answer, text):
        return text[:4000], "rules"
    return answer.strip()[:4000], "model"


def _new_numbers(answer: str, source: str) -> bool:
    source_numbers = set(re.findall(r"\d+(?:[,.]\d+)?", source))
    for number in re.findall(r"\d+(?:[,.]\d+)?", answer):
        if number not in source_numbers and number.replace(".", ",") not in source_numbers:
            return True
    return False
