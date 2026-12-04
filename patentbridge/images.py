"""Excel structure images. A configured OCSR stack may read them. It does not replace an SDF graph."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from patentbridge.config import CSPE_DIR
from patentbridge.sre import load_scaffold_library, recover

OCSR_KEYS = ("molscribe_python", "molscribe_checkpoint", "decimer_python", "segmentation_python")


def extract_structure_images(xlsx: Path, output_dir: Path) -> list[dict]:
    if str(CSPE_DIR) not in sys.path:
        sys.path.insert(0, str(CSPE_DIR))
    from cspe.parsers.excel_image_parser import ExcelImageParser

    records = ExcelImageParser(output_dir).parse(xlsx)
    images = []
    seen = set()
    for record in records:
        data = record.to_dict()
        number = _number(data.get("original_compound_id"))
        if number is None:
            number = _number_from_row(xlsx, (data.get("metadata") or {}).get("excel_row"))
        if number is None or number in seen:
            continue
        seen.add(number)
        images.append(
            {
                "compound_number": number,
                "path": data.get("image_path"),
                "locator": data.get("source_location") or f"compound {number} image",
                "recognition": "OCSR_NOT_CONFIGURED",
                "unresolved": False,
            }
        )
    return images


def inspect_ocsr(path: Path, sdf_present: bool = True) -> dict:
    """Check a user config. Relative files are looked up in weights_dir, then next to the config."""

    path = Path(path)
    if not path.is_file():
        return {"status": "OCSR_NOT_CONFIGURED", "reason": "Файл настроек не найден.", "missing": [str(path)], "config": None}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"status": "OCSR_NOT_CONFIGURED", "reason": "Файл настроек не читается как JSON.", "missing": [str(path)], "config": None}
    if not isinstance(data, dict):
        return {"status": "OCSR_NOT_CONFIGURED", "reason": "В файле настроек нужен объект JSON.", "missing": [], "config": None}
    weights_dir = _resolve_dir(data.get("weights_dir"), path)
    missing = []
    resolved = {}
    for key in OCSR_KEYS:
        value = data.get(key)
        if not value:
            missing.append(key)
            continue
        found = _resolve_file(str(value), path, weights_dir)
        if found is None:
            missing.append(f"{key}: {value}")
            continue
        resolved[key] = str(found)
    if missing:
        return {
            "status": "OCSR_NOT_CONFIGURED",
            "reason": "Не найдены программы или веса: " + ", ".join(missing),
            "missing": missing,
            "config": None,
        }
    config = dict(resolved)
    if "excel_single_structure" in data:
        config["excel_single_structure"] = bool(data["excel_single_structure"])
    if sdf_present:
        config["accept_consensus"] = False
    note = data.get("decimer_weights")
    if note:
        config["decimer_weights_note"] = str(note)
    return {"status": "configured", "reason": "Пути к программам и весам найдены.", "missing": [], "config": config}


def prepare_ocsr(path: Path, sdf_present: bool = True) -> dict | None:
    """Return a CSPE config only when every interpreter and the MolScribe checkpoint exist."""

    report = inspect_ocsr(path, sdf_present=sdf_present)
    config = report.get("config")
    if not config:
        return None
    return {key: value for key, value in config.items() if key != "decimer_weights_note"}


def _resolve_dir(value, config_path: Path) -> Path | None:
    if not value:
        return None
    raw = Path(str(value))
    if raw.is_absolute() and raw.is_dir():
        return raw
    beside = config_path.parent / raw
    if beside.is_dir():
        return beside
    if raw.is_dir():
        return raw
    return None


def _resolve_file(value: str, config_path: Path, weights_dir: Path | None) -> Path | None:
    raw = Path(value)
    if raw.is_absolute() and raw.is_file():
        return raw
    candidates = []
    if weights_dir is not None:
        candidates.append(weights_dir / raw.name)
        candidates.append(weights_dir / raw)
    candidates.append(config_path.parent / raw)
    candidates.append(raw)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def annotate_images(images: list[dict], molecules: list[dict], cspe_dir: Path, approve_image: bool = False) -> list[dict]:
    smiles = _smiles_by_number(molecules)
    predictions = _predictions(cspe_dir)
    annotated = []
    for image in images:
        number = image["compound_number"]
        decision = decide_image(
            smiles.get(number),
            predictions.get(number),
            approve_image=approve_image,
            image_name=image.get("path"),
        )
        updated = dict(image)
        updated.update(decision)
        if smiles.get(number) is None or decision.get("review_required"):
            primary, alternative = _proposal_pair(predictions.get(number))
            updated["model_smiles"] = primary
            updated["model_smiles_alt"] = alternative
        annotated.append(updated)
    return annotated


def decide_image(sdf_smiles: str | None, prediction: dict | None, approve_image: bool = False, image_name=None) -> dict:
    prediction = prediction or {}
    status = str(prediction.get("validation_status") or "").upper()
    selected = prediction.get("predicted_smiles") or prediction.get("selected_smiles")
    if not status and not selected:
        return {"recognition": "OCSR_NOT_CONFIGURED", "unresolved": False, "review_required": False}

    if sdf_smiles:
        if status in {"VALID", "CONSENSUS"} and selected and _same(selected, sdf_smiles):
            return {"recognition": "MATCHES_SDF", "unresolved": False, "review_required": False, "smiles": sdf_smiles}
        recovered = None
        if status in {"INVALID", "REVIEW_REQUIRED"} or not selected:
            recovered = recover(image_name, {"validation_status": "INVALID", "predicted_smiles": selected}, load_scaffold_library())
        return {
            "recognition": "CONFLICT" if selected else "INVALID",
            "unresolved": True,
            "review_required": True,
            "smiles": sdf_smiles,
            "recovery": recovered,
            "conflict": f"SDF kept; image prediction {selected or 'missing'}",
        }

    if status in {"INVALID", "REVIEW_REQUIRED"} or not selected:
        recovered = recover(image_name, {"validation_status": "INVALID", "predicted_smiles": selected}, load_scaffold_library())
        candidate = recovered.get("selected_smiles")
        if approve_image and candidate:
            return {"recognition": "RECOVERED", "unresolved": False, "review_required": False, "smiles": candidate, "recovery": recovered}
        return {"recognition": "INVALID", "unresolved": True, "review_required": True, "smiles": None, "recovery": recovered}

    if approve_image and selected:
        return {"recognition": status, "unresolved": False, "review_required": False, "smiles": selected}
    return {"recognition": status, "unresolved": True, "review_required": True, "smiles": None}


def canonical_structure(smiles: str) -> str:
    """Return one ordinary molecule. Query labels and broken text are refused."""

    from rdkit import Chem

    molecule = Chem.MolFromSmiles((smiles or "").strip())
    if molecule is None or molecule.GetNumHeavyAtoms() < 1:
        raise ValueError("RDKit не читает эту структуру. Поправьте SMILES и примите ещё раз.")
    if any(atom.GetAtomicNum() == 0 for atom in molecule.GetAtoms()):
        raise ValueError("Нужна обычная молекула, без меток X, Y и R.")
    if len(Chem.GetMolFrags(molecule)) != 1:
        raise ValueError("Структура должна быть одной молекулой, без разрывов.")
    return Chem.MolToSmiles(Chem.RemoveHs(molecule), isomericSmiles=True)


def _proposal_pair(prediction: dict | None) -> tuple[str, str]:
    prediction = prediction or {}
    first = _content(prediction.get("molscribe_prediction"))
    second = _content(prediction.get("decimer_prediction"))
    if not first:
        first, second = second, ""
    if second == first:
        second = ""
    return first, second


def _content(record) -> str:
    if not isinstance(record, dict):
        return ""
    content = record.get("content")
    return content.strip() if isinstance(content, str) else ""


def _predictions(cspe_dir: Path) -> dict[int, dict]:
    path = Path(cspe_dir) / "ocsr_validation.json"
    if not path.is_file():
        return {}
    found = {}
    for row in json.loads(path.read_text(encoding="utf-8")):
        record = row.get("record") or {}
        number = _number(record.get("original_compound_id"))
        if number is None:
            continue
        found[number] = row
    return found


def _smiles_by_number(molecules: list[dict]) -> dict[int, str]:
    found = {}
    for molecule in molecules:
        for source in molecule.get("sources") or []:
            props = ((source.get("metadata") or {}).get("original_properties") or {})
            number = _number(props.get("Compound_No"))
            if number is not None:
                found[number] = molecule.get("canonical_smiles")
    return found


def _number(value) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def _number_from_row(xlsx: Path, excel_row) -> int | None:
    if excel_row in (None, ""):
        return None
    import openpyxl

    book = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    sheet = book.active
    raw = sheet.cell(int(excel_row), 1).value
    return _number(raw)


def _same(left: str, right: str) -> bool:
    from rdkit import Chem

    def canonical(smiles: str) -> str | None:
        molecule = Chem.MolFromSmiles(smiles)
        if molecule is None:
            return None
        return Chem.MolToSmiles(molecule)

    return canonical(left) is not None and canonical(left) == canonical(right)
