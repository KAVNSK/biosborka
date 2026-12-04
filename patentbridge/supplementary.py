"""Import organizer-supplied hERG, PK and analytical data without altering CSPE.

This module belongs to the participant-5 evidence/application layer. It only
normalizes source records and never changes chemical graphs or Markush models.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from pathlib import PurePosixPath
from typing import Any

import openpyxl
from rdkit import Chem

from patentbridge.notes import read_docx


def _norm(value: Any) -> str:
    text = str(value or "").strip().lower().replace("ё", "е")
    return re.sub(r"[^a-zа-я0-9]+", "", text)


def _rows(path: Path) -> list[tuple[str, list[str], list[dict[str, Any]]]]:
    """Return sheets as (name, headers, records), finding the header in first 12 rows."""
    if not path or not Path(path).is_file():
        return []
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    result = []
    for sheet in book.worksheets:
        raw = list(sheet.iter_rows(values_only=True))
        header_at = None
        headers: list[str] = []
        for i, row in enumerate(raw[:12]):
            cells = [str(x).strip() if x is not None else "" for x in row]
            joined = " ".join(_norm(x) for x in cells)
            if any(token in joined for token in ("образец", "образца", "compoundno", "compound", "ismcode")):
                header_at, headers = i, cells
                break
        if header_at is None:
            continue
        keys = [_norm(x) for x in headers]
        records = []
        for row in raw[header_at + 1:]:
            if not row or not any(x is not None and str(x).strip() for x in row):
                continue
            record = {}
            for i, key in enumerate(keys):
                if key:
                    record[key] = row[i] if i < len(row) else None
            records.append(record)
        result.append((sheet.title, keys, records))
    book.close()
    return result


def _find(record: dict[str, Any], *aliases: str) -> Any:
    for alias in aliases:
        key = _norm(alias)
        if key in record and record[key] is not None and str(record[key]).strip() != "":
            return record[key]
    return None


def _number(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else None


def code_crosswalk(sdf_path: Path, activity_path: Path | None = None) -> dict[str, int]:
    """Map private organizer codes to public sequential Compound_No values."""
    mapping: dict[str, int] = {}
    if sdf_path and Path(sdf_path).is_file():
        for mol in Chem.SDMolSupplier(str(sdf_path), removeHs=True):
            if mol is None:
                continue
            code = mol.GetProp("IDNUMBER").strip() if mol.HasProp("IDNUMBER") else ""
            number = _number(mol.GetProp("Compound_No")) if mol.HasProp("Compound_No") else None
            if code and number is not None:
                mapping[code] = number
    if activity_path and Path(activity_path).is_file():
        for _sheet, _headers, records in _rows(Path(activity_path)):
            for record in records:
                code = _find(record, "ISM_code", "IDNUMBER", "Код образца", "Образец")
                number = _number(_find(record, "Compound_No", "Номер соединения", "Соединение"))
                if code and number is not None and str(code).strip().upper().startswith("ISM"):
                    mapping.setdefault(str(code).strip(), number)
    return mapping


def normalize_sdf_ids(sdf_path: Path, activity_path: Path | None, output_dir: Path) -> Path:
    """Add Compound_No from the organizer crosswalk if SDF only has IDNUMBER.

    The original SDF is never overwritten. This is metadata normalization only;
    atom/bond graphs and stereochemistry are copied unchanged.
    """
    sdf_path = Path(sdf_path)
    supplier = list(Chem.SDMolSupplier(str(sdf_path), removeHs=False))
    needs_mapping = any(mol is not None and not mol.HasProp("Compound_No") for mol in supplier)
    if not needs_mapping:
        return sdf_path
    mapping = code_crosswalk(sdf_path, activity_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / "structures_normalized.sdf"
    writer = Chem.SDWriter(str(target))
    missing = []
    for index, mol in enumerate(supplier, start=1):
        if mol is None:
            continue
        if not mol.HasProp("Compound_No"):
            code = mol.GetProp("IDNUMBER").strip() if mol.HasProp("IDNUMBER") else ""
            number = mapping.get(code)
            if number is None:
                missing.append(code or f"record {index}")
            else:
                mol.SetProp("Compound_No", str(number))
        writer.write(mol)
    writer.close()
    if missing:
        target.unlink(missing_ok=True)
        raise ValueError("Не удалось связать IDNUMBER с Compound_No для: " + ", ".join(missing))
    return target


def extract_supplementary_zip(zip_path: Path, output_dir: Path) -> Path:
    """Safely extract supported organizer documents, including one nested ZIP level."""
    zip_path = Path(zip_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    allowed = {".xlsx", ".docx", ".sdf", ".csv", ".txt", ".json", ".zip"}
    total_bytes = 0
    extracted_files = 0

    def unpack(archive_path: Path, target_dir: Path, depth: int) -> None:
        nonlocal total_bytes, extracted_files
        if depth > 2:
            return
        with zipfile.ZipFile(archive_path) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                rel = PurePosixPath(info.filename)
                if rel.is_absolute() or ".." in rel.parts:
                    continue
                suffix = Path(rel.name).suffix.lower()
                if suffix not in allowed:
                    continue
                # Refuse symlinks and suspiciously large expansion ratios.
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    continue
                if info.file_size > 100 * 1024 * 1024:
                    continue
                total_bytes += info.file_size
                extracted_files += 1
                if total_bytes > 300 * 1024 * 1024 or extracted_files > 500:
                    raise ValueError("Дополнительный ZIP слишком велик: превышен лимит распаковки.")
                destination = target_dir.joinpath(*rel.parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                data = archive.read(info)
                destination.write_bytes(data)
                if suffix == ".zip":
                    nested_dir = destination.with_suffix("")
                    nested_dir.mkdir(parents=True, exist_ok=True)
                    unpack(destination, nested_dir, depth + 1)

    unpack(zip_path, output_dir, 0)
    return output_dir


def load_supplementary(source_files: dict[str, Path], sdf_path: Path, activity_path: Path | None) -> dict:
    crosswalk = code_crosswalk(sdf_path, activity_path)
    herg_rows: dict[int, dict] = {}
    herg_controls: list[dict] = []
    pk_rows: dict[int, dict] = {}

    herg_path = source_files.get("herg_xlsx")
    if herg_path:
        for _sheet, _headers, records in _rows(Path(herg_path)):
            for record in records:
                sample = str(_find(record, "Образец", "Sample", "Код образца") or "").strip()
                value = _float(_find(record, "IC50, мкМ", "IC50, uM", "IC50, µM", "IC50"))
                if not sample or value is None:
                    continue
                if sample.lower().startswith("ref"):
                    herg_controls.append({"sample": sample, "value": value, "unit": "µM"})
                    continue
                number = crosswalk.get(sample)
                if number is not None:
                    herg_rows[number] = {"value": value, "unit": "µM", "category": herg_category(value), "source_code": sample}

    pk_path = source_files.get("pk_xlsx")
    if pk_path:
        for _sheet, _headers, records in _rows(Path(pk_path)):
            for record in records:
                sample = str(_find(record, "Образец", "Sample", "Код образца") or "").strip()
                number = crosswalk.get(sample)
                if number is None:
                    continue
                pk_rows[number] = {
                    "route": _find(record, "Введение", "Route"),
                    "dose_mg_kg": _float(_find(record, "Доза, мг/кг", "Dose, mg/kg")),
                    "cmax": _float(_find(record, "Cmax, нг/мл", "Cmax, ng/mL")),
                    "cmax_unit": "ng/mL",
                    "half_life": _float(_find(record, "T1/2, ч", "T1/2, h", "Half-life, h")),
                    "half_life_unit": "h",
                    "auc_0_24": _float(_find(record, "AUC0–24, нг·ч/мл", "AUC0-24, ng·h/mL", "AUC0–24")),
                    "auc_unit": "ng·h/mL",
                    "brain_plasma_ratio": _float(_find(record, "Мозг/плазма, 4 ч (мл/г)", "Brain/plasma, 4 h")),
                    "brain_plasma_unit": "mL/g",
                    "source_code": sample,
                }

    text = {}
    for key in ("herg_docx", "pk_docx", "lcms_docx", "project_brief"):
        path = source_files.get(key)
        text[key] = read_docx(Path(path)) if path and Path(path).is_file() else ""

    return {
        "code_crosswalk": crosswalk,
        "herg": herg_rows,
        "herg_controls": herg_controls,
        "pk": pk_rows,
        "herg_method": text["herg_docx"],
        "pk_method": text["pk_docx"],
        "lcms_method": text["lcms_docx"],
        "project_brief": text["project_brief"],
    }


def herg_category(value: float | None) -> str | None:
    if value is None:
        return None
    if value < 10:
        return "A"
    if value <= 20:
        return "B"
    return "C"


def activity_category(value: float | None, scheme: dict | None = None) -> str | None:
    """Project-leader bins: A (0,50], B (50,1000], C (1000,10000]."""
    if value is None:
        return None
    if value <= 0:
        return "OUT_OF_RANGE"
    bins = (scheme or {}).get("bins") or [
        {"label": "A", "max": 50},
        {"label": "B", "max": 1000},
        {"label": "C", "max": 10000},
    ]
    for row in bins:
        maximum = row.get("max")
        if maximum is None or value <= float(maximum):
            return str(row["label"])
    return "OUT_OF_RANGE"


def _float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    try:
        return float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None
