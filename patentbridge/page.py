"""The one local page. It writes a run folder and calls the same pipeline as the command line."""

from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path

from patentbridge.config import ROOT, Settings
from patentbridge.draft import _model_sentence, _refusal_lines
from patentbridge.markush_registry import check_class_rows
from patentbridge.pipeline import open_formula, run

GUI_ROOT = ROOT / "work" / "gui"
PAGE = Path(__file__).resolve().parent / "static" / "index.html"


def scheme_from_thresholds(limit_a: float, limit_b: float, limit_c: float) -> dict:
    if not (limit_a < limit_b < limit_c):
        raise ValueError("Пороги должны расти: граница A меньше B, граница B меньше C.")
    return {
        "scheme_id": "page",
        "assay_id": "*",
        "unit": "nM",
        "boundary_rule": "upper_inclusive",
        "bins": [
            {"label": "A", "min": 0, "max": limit_a, "wording": "высокая активность"},
            {"label": "B", "min": limit_a, "max": limit_b, "wording": "умеренная активность"},
            {"label": "C", "min": limit_b, "max": limit_c, "wording": "низкая активность"},
            {"label": "D", "min": limit_c, "max": None, "wording": "активность не выявлена"},
        ],
    }


def key_is_saved(path: Path | None = None) -> bool:
    if os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("PATENTBRIDGE_API_KEY"):
        return True
    source = path or (ROOT / ".env")
    if not source.is_file():
        return False
    for line in source.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("DEEPSEEK_API_KEY=") or line.strip().startswith("PATENTBRIDGE_API_KEY="):
            return bool(line.split("=", 1)[1].strip().strip('"').strip("'"))
    return False


def store_key(value: str, path: Path | None = None) -> None:
    """Write a new DeepSeek key. An empty value leaves the saved key in place."""

    text = value.strip()
    if not text:
        return
    target = path or (ROOT / ".env")
    lines = target.read_text(encoding="utf-8").splitlines() if target.is_file() else []
    kept = [
        line
        for line in lines
        if not line.strip().startswith("DEEPSEEK_API_KEY=") and not line.strip().startswith("PATENTBRIDGE_API_KEY=")
    ]
    kept.append(f"DEEPSEEK_API_KEY={text}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(kept) + "\n", encoding="utf-8")
    os.environ["DEEPSEEK_API_KEY"] = text


def parse_threshold(value: str, label: str) -> float:
    try:
        return float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Порог {label} должен быть числом.") from exc


def class_rows_from_form(variants: list[str], smarts: list[str], replacements: list[str]) -> list[dict]:
    rows = []
    width = max(len(variants), len(smarts), len(replacements), 0)
    for index in range(width):
        variant = variants[index].strip() if index < len(variants) else ""
        pattern = smarts[index].strip() if index < len(smarts) else ""
        replacement = replacements[index].strip() if index < len(replacements) else ""
        if not variant and not pattern and not replacement:
            continue
        rows.append(
            {
                "id": f"class-{index + 1}",
                "variant_smiles": variant,
                "class_smarts": pattern,
                "replacement_smiles": [replacement] if replacement else [],
            }
        )
    message = check_class_rows(rows)
    if message:
        raise ValueError(message)
    return rows


def start_page_run(
    uploads: dict[str, tuple[str, bytes]],
    *,
    language: str,
    limit_a: str,
    limit_b: str,
    limit_c: str,
    compress: bool,
    api_key: str,
    interpreters: dict[str, str],
    checkpoint: tuple[str, bytes] | None,
    class_rows: list[dict],
) -> dict:
    missing = [name for name in ("sdf", "xlsx", "bio", "synth") if name not in uploads]
    if missing:
        raise ValueError("Нужны все четыре файла: структуры, таблица, записка биолога и записка синтетика.")
    if language not in {"ru", "en"}:
        raise ValueError("Язык черновика — ru или en.")
    scheme = scheme_from_thresholds(
        parse_threshold(limit_a, "A"),
        parse_threshold(limit_b, "B"),
        parse_threshold(limit_c, "C"),
    )
    _check_recognition(interpreters, checkpoint)
    if api_key.strip():
        store_key(api_key)
    run_id = uuid.uuid4().hex[:12]
    folder = GUI_ROOT / run_id
    incoming = folder / "input"
    output = folder / "output"
    incoming.mkdir(parents=True)
    sources = {}
    for key, (filename, payload) in uploads.items():
        safe = Path(filename).name or key
        path = incoming / safe
        path.write_bytes(payload)
        sources[key] = path
    (folder / "scheme.json").write_text(json.dumps(scheme, ensure_ascii=False, indent=2), encoding="utf-8")
    classes_path = folder / "classes.json"
    classes_path.write_text(json.dumps({"expansions": class_rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    ocsr_path = _write_ocsr(folder, interpreters, checkpoint) or (folder / "no-ocsr.json")
    settings = Settings(
        language=language,
        provider="deepseek",
        model="deepseek-chat",
        api_key=None if compress else "",
        scheme_path=folder / "scheme.json",
        ocsr_path=ocsr_path,
        classes_path=classes_path,
    )
    report = run(incoming, output, settings, sources=sources)
    return {"run_id": run_id, "report": report, "view": view_for(run_id)}


def accept_page_formula(run_id: str, markush_id: str) -> dict:
    output = _output(run_id)
    report = open_formula(output, markush_id)
    return {"run_id": run_id, "report": report, "view": view_for(run_id)}


def view_for(run_id: str) -> dict:
    output = _output(run_id)
    report = json.loads((output / "run_report.json").read_text(encoding="utf-8"))
    bundle = json.loads((output / "bundle.json").read_text(encoding="utf-8"))
    slots = json.loads((output / "markush_slots.json").read_text(encoding="utf-8"))
    findings = json.loads((output / "findings.json").read_text(encoding="utf-8"))
    language = report.get("language") or "ru"
    balanced = next(item for item in slots if item["slot"] == "balanced")
    narrow = next(item for item in slots if item["slot"] == "conservative")
    broad = next(item for item in slots if item["slot"] == "broad")
    cards = []
    for model in narrow.get("models") or []:
        figure = _figure(output, model, single=len(narrow.get("models") or []) == 1)
        cards.append(
            {
                "id": model["id"],
                "text": _model_sentence(model, language, bundle),
                "figure": f"/ui/runs/{run_id}/figure/{model['id']}" if figure else None,
            }
        )
    remarks = []
    for item in findings:
        object_name = item.get("object") or ""
        detail = item.get("detail") or ""
        line = f"{object_name}: {detail}".strip(": ")
        if line:
            remarks.append(line)
    rejected = []
    for model in broad.get("models") or []:
        for item in model.get("rejected") or []:
            rejected.append(_class_rejection(item))
    hypothetical = sum(len(model.get("hypothetical") or []) for model in broad.get("models") or [])
    claims = {"BLOCKED": "закрыт", "DRAFT": "черновик"}.get(report.get("claims_status"), report.get("claims_status"))
    return {
        "status": report.get("status"),
        "compounds": report.get("compounds"),
        "claims": claims,
        "refusals": _refusal_lines(balanced.get("refusals") or [], language),
        "formulas": cards,
        "remarks": remarks,
        "errors": list(report.get("validation_errors") or []) + list(report.get("unknown_numbers") or []),
        "broad": _broad_sentence(broad, hypothetical),
        "rejected": rejected,
        "procedures": "Текст взят из файлов." if not report.get("model_procedures") else "Часть методик сжата моделью.",
        "docx": f"/ui/runs/{run_id}/docx",
        "medium": _medium_sentence(balanced),
        "structures": [
            {
                "id": compound["id"],
                "number": str((compound.get("original_ids") or ["?"])[0]),
                "image": f"/ui/runs/{run_id}/compound/{compound['id']}",
            }
            for compound in bundle["scientific_data"]["compounds"]
            if (compound.get("structure") or {}).get("smiles")
        ],
    }


def compound_png(run_id: str, compound_id: str) -> bytes:
    """Draw one SDF structure. The picture is not a substitute for the graph."""

    import io

    from rdkit import Chem
    from rdkit.Chem import Draw

    bundle = json.loads((_output(run_id) / "bundle.json").read_text(encoding="utf-8"))
    compound = next((item for item in bundle["scientific_data"]["compounds"] if item["id"] == compound_id), None)
    smiles = ((compound or {}).get("structure") or {}).get("smiles")
    molecule = Chem.MolFromSmiles(smiles or "")
    if molecule is None:
        raise FileNotFoundError("Структура не рисуется.")
    image = Draw.MolToImage(molecule, size=(360, 220))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _medium_sentence(balanced: dict) -> str:
    gain = balanced.get("breadth_gain") or 0
    if gain:
        return f"Средняя формула добавила структур: {gain}. В пункт они не входят."
    return "Средняя формула новых структур не добавила."


def docx_path(run_id: str) -> Path:
    path = _output(run_id) / "application.docx"
    if not path.is_file():
        raise FileNotFoundError("Файл заявки не найден.")
    return path


def figure_file(run_id: str, model_id: str) -> Path:
    output = _output(run_id)
    slots = json.loads((output / "markush_slots.json").read_text(encoding="utf-8"))
    narrow = next(item for item in slots if item["slot"] == "conservative")
    model = next((item for item in narrow.get("models") or [] if item["id"] == model_id), None)
    if model is None:
        raise FileNotFoundError("Формула не найдена.")
    path = _figure(output, model, single=len(narrow.get("models") or []) == 1)
    if path is None:
        raise FileNotFoundError("Рисунка этой формулы нет.")
    return path


def _check_recognition(interpreters: dict[str, str], checkpoint: tuple[str, bytes] | None) -> None:
    filled = [value.strip() for value in interpreters.values() if value.strip()]
    if not filled and checkpoint is None:
        return
    labels = {
        "molscribe_python": "интерпретатор MolScribe",
        "decimer_python": "интерпретатор DECIMER",
        "segmentation_python": "интерпретатор сегментации",
    }
    if checkpoint is None or not all(interpreters.get(key, "").strip() for key in labels):
        raise ValueError("Для распознавания нужны три интерпретатора и файл весов MolScribe. Иначе оставьте блок пустым.")
    for key, label in labels.items():
        path = Path(interpreters[key].strip())
        if not path.is_file():
            raise ValueError(f"Не найден {label}: {path}")


def _write_ocsr(folder: Path, interpreters: dict[str, str], checkpoint: tuple[str, bytes] | None) -> Path | None:
    if checkpoint is None:
        return None
    name = Path(checkpoint[0]).name or "checkpoint.pth"
    target = folder / name
    target.write_bytes(checkpoint[1])
    payload = {
        "molscribe_python": str(Path(interpreters["molscribe_python"].strip())),
        "molscribe_checkpoint": str(target),
        "decimer_python": str(Path(interpreters["decimer_python"].strip())),
        "segmentation_python": str(Path(interpreters["segmentation_python"].strip())),
        "excel_single_structure": True,
    }
    path = folder / "ocsr.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _figure(output: Path, model: dict, single: bool) -> Path | None:
    relative = model.get("visualization_file")
    if relative:
        png = (output / "cspe" / relative).with_suffix(".png")
        if png.is_file() and _inside(output, png):
            return png
    fallback = output / "figures" / "markush_conservative.png"
    if single and fallback.is_file():
        return fallback
    return None


def _inside(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def _broad_sentence(broad: dict, hypothetical: int) -> str:
    if broad.get("status") == "module_not_connected" or not broad.get("models"):
        return "Широкая формула не строилась: список классов пуст."
    if hypothetical:
        return f"Широкая формула добавила структур: {hypothetical}. В пункт формулы они не входят."
    return "Широкая формула проверена. Классы новых структур не добавили."


def _class_rejection(item: dict) -> str:
    reasons = {
        "source_not_in_class": "класс не покрывает заместитель",
        "variant_not_in_balanced_model": "этого заместителя нет в найденной формуле",
        "replacement_rejected": "замена не входит в класс",
        "reconstruct_failed": "из замены не собралась структура",
    }
    reason = reasons.get(item.get("reason"), item.get("reason") or "строка не принята")
    return f"Класс не применён: {reason}."


def _output(run_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12}", run_id or ""):
        raise FileNotFoundError("Прогон не найден.")
    output = GUI_ROOT / run_id / "output"
    if not (output / "run_report.json").is_file():
        raise FileNotFoundError("Прогон не найден.")
    return output

