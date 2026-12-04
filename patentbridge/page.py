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
from patentbridge.bundle import _number
from patentbridge.images import _predictions, _proposal_pair, canonical_structure
from patentbridge.pipeline import accept_user_structure, open_formula, run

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
    technical_problem: str = "",
    technical_result: str = "",
    adaptive_markush: bool = False,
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
        path = incoming / key / safe
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        sources[key] = path
    (folder / "scheme.json").write_text(json.dumps(scheme, ensure_ascii=False, indent=2), encoding="utf-8")
    classes_path = folder / "classes.json"
    classes_path.write_text(json.dumps({"expansions": class_rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    ocsr_path = _write_ocsr(folder, interpreters, checkpoint)
    settings = Settings(
        language=language,
        provider="deepseek",
        model="deepseek-chat",
        api_key=None,
        adaptive_markush=adaptive_markush,
        scheme_path=folder / "scheme.json",
        ocsr_path=ocsr_path,
        classes_path=classes_path,
        technical_problem=technical_problem,
        technical_result=technical_result,
        prior_art_results_path=sources.pop("prior_art_results", None),
    )
    report = run(incoming, output, settings, sources=sources)
    return {"run_id": run_id, "report": report, "view": view_for(run_id)}


def accept_page_image(run_id: str, number: int, smiles: str) -> dict:
    output = _output(run_id)
    report = accept_user_structure(output, number, smiles)
    return {"run_id": run_id, "report": report, "view": view_for(run_id)}


def accept_page_formula(run_id: str, markush_id: str, approve: bool = False) -> dict:
    output = _output(run_id)
    report = open_formula(output, markush_id, approve=approve)
    return {"run_id": run_id, "report": report, "view": view_for(run_id)}


def view_for(run_id: str) -> dict:
    output = _output(run_id)
    report = json.loads((output / "run_report.json").read_text(encoding="utf-8"))
    bundle = json.loads((output / "bundle.json").read_text(encoding="utf-8"))
    slots = json.loads((output / "markush_slots.json").read_text(encoding="utf-8"))
    findings = json.loads((output / "findings.json").read_text(encoding="utf-8"))
    gap_path = output / "scientific_gap_report.json"
    gap_report = json.loads(gap_path.read_text(encoding="utf-8")) if gap_path.is_file() else {"findings": [], "counts": {}}
    prior_path = output / "prior_art_audit.json"
    prior = json.loads(prior_path.read_text(encoding="utf-8")) if prior_path.is_file() else {}
    language = report.get("language") or "ru"
    selected_markush_id = bundle.get("selected_markush_id")
    selected_markush_record = next((item for item in bundle.get("scientific_data", {}).get("markush", []) if item.get("id") == selected_markush_id), None)
    selected_markush_approval = (selected_markush_record or {}).get("approval")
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
    for item in list(findings) + list(gap_report.get("findings") or []):
        object_name = item.get("object") or ""
        detail = item.get("detail") or ""
        line = f"{item.get('severity', '')} {object_name}: {detail}".strip(": ")
        if line:
            remarks.append(line)
    rejected = []
    for model in broad.get("models") or []:
        for item in model.get("rejected") or []:
            rejected.append(_class_rejection(item))
    hypothetical = sum(len(model.get("hypothetical") or []) for model in broad.get("models") or [])
    claims = {"BLOCKED": "закрыт", "DRAFT": "черновик", "REVIEW_REQUIRED": "требует экспертной проверки"}.get(report.get("claims_status"), report.get("claims_status"))
    return {
        "status": report.get("status"),
        "compounds": report.get("compounds"),
        "cspe_status": report.get("cspe_status") or "",
        "ocsr": report.get("ocsr") or "",
        "provider": report.get("provider") or "none",
        "provider_errors_count": len(report.get("provider_errors") or []),
        "draft_polished": bool(report.get("draft_polished")),
        "model_review_status": report.get("model_review_status") or "SKIPPED_NO_MODEL",
        "model_review_items": report.get("model_review_items") or 0,
        "claims": claims,
        "claims_validation": report.get("claims_validation_status"),
        "claims_profile": report.get("claims_profile", "RU"),
        "claims_export_ready": report.get("claims_export_ready"),
        "scientific_gap_counts": gap_report.get("counts"),
        "markush_merge_candidates": report.get("markush_merge_candidates"),
        "shared_synthesis_methods": report.get("shared_synthesis_methods"),
        "prior_art_status": report.get("prior_art_status"),
        "prior_art_model": prior.get("model_recommendations") or {},
        "prior_art_hits": (prior.get("imported_results") or {}).get("hits", [])[:100],
        "refusals": _refusal_lines(balanced.get("refusals") or [], language),
        "formulas": cards,
        "unified_markush": report.get("unified_markush") or {},
        "unified_artifacts": {mode: f"/ui/runs/{run_id}/artifact/unified_{mode}.png"
                              for mode in ("narrow", "medium", "broad")
                              if (output / f"unified_{mode}.png").is_file()},
        "remarks": remarks,
        "errors": list(report.get("validation_errors") or []) + list(report.get("unknown_numbers") or []),
        "broad": _broad_sentence(broad, hypothetical),
        "rejected": rejected,
        "procedures": f"Текст взят из файлов; {report.get('shared_synthesis_methods', 0)} общих стадий вынесены отдельно." if not report.get("model_procedures") else "Часть методик сжата моделью.",
        "docx": f"/ui/runs/{run_id}/docx",
        "draft_sections": _draft_sections(output),
        "artifacts": {name: f"/ui/runs/{run_id}/artifact/{name}" for name in ("scientific_review.docx", "run_report.json", "claims_validation.json", "claims_sidecar.json", "scientific_gap_report.json", "markush_consolidation.json", "synthesis_organization.json", "sar_report.json", "prior_art_audit.json", "model_review.json", "pct_claims.json") if (output / name).is_file()},
        "medium": _medium_sentence(balanced),
        "structures": _structure_cards(bundle, run_id),
        "examples": _example_sentence(bundle["scientific_data"]["compounds"], narrow.get("models") or []),
        "evidence": _table_rows(bundle["scientific_data"].get("evidence") or []),
        "matrix": _evidence_matrix(bundle),
        "unresolved": _link_rows(bundle.get("unresolved_relationships") or []),
        "detector": _gap_rows(findings + (gap_report.get("findings") or []), bundle.get("unresolved_relationships") or []),
        "narrow_figure": cards[0]["figure"] if cards else None,
        "broad_figure": _slot_figure_url(output, run_id),
        "image_reviews": _image_reviews(output, run_id),
        "selected_markush_id": selected_markush_id,
        "selected_markush_approval": selected_markush_approval,
    }


def compound_png(run_id: str, compound_id: str) -> bytes:
    """Draw one SDF structure. The picture is not a substitute for the graph."""

    import io

    from rdkit import Chem
    from rdkit.Chem import Draw

    bundle = json.loads((_output(run_id) / "bundle.json").read_text(encoding="utf-8"))
    compound = next((item for item in bundle["scientific_data"]["compounds"] if item["id"] == compound_id), None)
    smiles = ((compound or {}).get("structure") or {}).get("smiles") or (compound or {}).get("smiles")
    molecule = Chem.MolFromSmiles(smiles or "")
    if molecule is None:
        raise FileNotFoundError("Структура не рисуется.")
    from rdkit.Chem import rdDepictor

    from patentbridge.depict import place_cubane

    rdDepictor.Compute2DCoords(molecule)
    place_cubane(molecule)
    image = Draw.MolToImage(molecule, size=(360, 220))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _medium_sentence(balanced: dict) -> str:
    gain = balanced.get("breadth_gain") or 0
    if gain:
        return f"Средняя формула добавила структур: {gain}. В пункт они не входят."
    return "Средняя формула новых структур не добавила."


def slot_figure(run_id: str, name: str) -> Path:
    if name not in {"markush_broad", "markush_broad_1"}:
        raise FileNotFoundError("Рисунка этой формулы нет.")
    path = _output(run_id) / "figures" / f"{name}.png"
    if not path.is_file():
        raise FileNotFoundError("Рисунка этой формулы нет.")
    return path


def _structure_cards(bundle: dict, run_id: str) -> list[dict]:
    values = {}
    categories = {}
    for row in bundle["scientific_data"].get("results") or []:
        if row.get("availability") != "PRESENT" or row.get("value") is None:
            continue
        values.setdefault(row["compound_id"], {})[row["assay_id"]] = row["value"]
        categories.setdefault(row["compound_id"], {})[row["assay_id"]] = row.get("category") or ""
    cards = []
    for compound in bundle["scientific_data"]["compounds"]:
        smiles = (compound.get("structure") or {}).get("smiles") or compound.get("smiles")
        if not smiles:
            continue
        measured = values.get(compound["id"], {})
        category = categories.get(compound["id"], {})
        formula, mass = _formula_mass(smiles)
        cards.append(
            {
                "id": compound["id"],
                "number": str((compound.get("original_ids") or ["?"])[0]),
                "image": f"/ui/runs/{run_id}/compound/{compound['id']}",
                "smiles": smiles,
                "formula": formula,
                "mass": mass,
                "enzyme": _ic50(measured.get("usp1_enzymatic")),
                "enzyme_category": category.get("usp1_enzymatic") or "нет",
                "cell": _ic50(measured.get("cell_proliferation")),
                "cell_category": category.get("cell_proliferation") or "нет",
            }
        )
    return cards


def _formula_mass(smiles: str) -> tuple[str, str]:
    from rdkit import Chem
    from rdkit.Chem import Descriptors, rdMolDescriptors

    molecule = Chem.MolFromSmiles(smiles)
    if molecule is None:
        return "—", "—"
    return rdMolDescriptors.CalcMolFormula(molecule), f"{Descriptors.MolWt(molecule):.2f}"


def _draft_sections(output: Path) -> list[dict]:
    path = output / "draft.json"
    draft = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    titles = (
        ("technical_field", "Область техники"),
        ("background", "Уровень техники"),
        ("summary", "Сущность изобретения"),
        ("detailed_description", "Подробное описание"),
        ("examples", "Примеры"),
        ("claims", "Формула изобретения"),
        ("scientific_review", "Научный комментарий"),
    )
    return [{"title": title, "text": draft.get(key) or ""} for key, title in titles]


def _ic50(value) -> str:
    if value is None:
        return "нет"
    number = float(value)
    text = str(int(number)) if number.is_integer() else str(number)
    return f"{text} нМ"


def _example_sentence(compounds: list[dict], models: list[dict]) -> str:
    covered = set()
    for model in models:
        covered.update(model.get("covered_compound_ids") or [])
    labels = []
    for compound in compounds:
        if compound["id"] in covered:
            continue
        label = str((compound.get("original_ids") or ["?"])[0])
        if label not in labels:
            labels.append(label)
    labels.sort(key=lambda text: int(text) if text.isdigit() else 10**9)
    if not labels:
        return "Все соединения с графом вошли в узкие формулы."
    if len(labels) == 1:
        return f"Соединение {labels[0]} осталось примером: ни одна узкая формула его не собрала."
    joined = ", ".join(labels)
    return f"Соединения {joined} остались примерами: ни одна узкая формула их не собрала."


def _table_rows(records: list[dict]) -> list[dict]:
    rows = []
    for item in records:
        text = " ".join(str(item.get("original_text") or "").split())
        if len(text) > 160:
            text = text[:157] + "..."
        rows.append(
            {
                "source": item.get("source_id") or "",
                "where": item.get("locator") or "",
                "text": text,
            }
        )
    return rows


def _evidence_matrix(bundle: dict) -> list[dict]:
    activities = {}
    for row in bundle["scientific_data"].get("results") or []:
        if row.get("availability") != "PRESENT" or row.get("value") is None:
            continue
        activities.setdefault(row["compound_id"], {})[row["assay_id"]] = _ic50(row["value"])
    synthesized = {item.get("compound_id") for item in bundle["scientific_data"].get("syntheses") or []}
    open_counts = {}
    for item in bundle.get("unresolved_relationships") or []:
        for compound_id in item.get("candidate_entity_ids") or []:
            open_counts[compound_id] = open_counts.get(compound_id, 0) + 1
    rows = []
    for compound in bundle["scientific_data"]["compounds"]:
        smiles = (compound.get("structure") or {}).get("smiles") or compound.get("smiles")
        if not smiles:
            continue
        measured = activities.get(compound["id"], {})
        open_count = open_counts.get(compound["id"], 0)
        rows.append(
            {
                "number": str((compound.get("original_ids") or ["?"])[0]),
                "structure": "есть",
                "synthesis": "есть" if compound["id"] in synthesized else "нет",
                "enzyme": measured.get("usp1_enzymatic", "нет"),
                "cell": measured.get("cell_proliferation", "нет"),
                "open": str(open_count) if open_count else "нет",
            }
        )
    return rows


def _gap_rows(findings: list[dict], unresolved: list[dict]) -> list[dict]:
    severity = {"blocking": "блокирует", "major": "существенно", "minor": "замечание"}
    rows = []
    for item in findings:
        rows.append(
            {
                "rule": item.get("rule_id") or "",
                "name": item.get("rule") or "",
                "severity": severity.get(item.get("severity"), item.get("severity") or ""),
                "object": item.get("object") or "",
                "detail": item.get("detail") or "",
                "recommendation": item.get("recommendation") or "",
            }
        )
    for item in unresolved:
        rows.append(
            {
                "rule": item.get("id") or "",
                "name": "Неразобранная связь",
                "severity": "существенно",
                "object": item.get("locator") or "",
                "detail": item.get("question") or "",
                "recommendation": item.get("question") or "",
            }
        )
    return rows


def _link_rows(records: list[dict]) -> list[dict]:
    return [
        {
            "source": item.get("source_id") or "",
            "where": item.get("locator") or "",
            "text": item.get("question") or "",
        }
        for item in records
    ]


def _slot_figure_url(output: Path, run_id: str) -> str | None:
    for name in ("markush_broad_1", "markush_broad"):
        if (output / "figures" / f"{name}.png").is_file():
            return f"/ui/runs/{run_id}/slot-figure/{name}"
    return None


def source_image(run_id: str, number: int) -> Path:
    output = _output(run_id)
    images = json.loads((output / "image_records.json").read_text(encoding="utf-8"))
    record = next((item for item in images if item.get("compound_number") == int(number)), None)
    if record is None:
        raise FileNotFoundError("Картинка соединения не найдена.")
    path = Path(record.get("path") or "")
    if not path.is_file() or not _inside(output, path):
        raise FileNotFoundError("Картинка соединения не найдена.")
    return path


def _image_reviews(output: Path, run_id: str) -> list[dict]:
    path = output / "image_records.json"
    molecules_path = output / "cspe" / "molecules.json"
    if not path.is_file() or not molecules_path.is_file():
        return []
    known = {}
    for molecule in json.loads(molecules_path.read_text(encoding="utf-8")):
        number = _number(molecule)
        if number is not None and molecule.get("canonical_smiles"):
            known[number] = molecule["canonical_smiles"]
    reviews = []
    predictions = None
    for image in json.loads(path.read_text(encoding="utf-8")):
        number = image.get("compound_number")
        if number is None or image.get("recognition") == "USER_CONFIRMED":
            continue
        existing = known.get(number)
        if existing and not (image.get("review_required") or image.get("recognition") in {"INVALID", "CONFLICT"}):
            continue
        primary = image.get("model_smiles") or ""
        alternative = image.get("model_smiles_alt") or ""
        if not primary and not alternative:
            if predictions is None:
                predictions = _predictions(output / "cspe")
            primary, alternative = _proposal_pair(predictions.get(number))
        reviews.append(
            {
                "number": number,
                "image": f"/ui/runs/{run_id}/source-image/{number}",
                "model_smiles": primary,
                "model_smiles_alt": alternative,
                "existing_smiles": existing,
                "prefill": "" if existing else (_readable_smiles(primary) or _readable_smiles(alternative)),
            }
        )
    return reviews


def _readable_smiles(smiles: str) -> str:
    if not smiles:
        return ""
    try:
        return canonical_structure(smiles)
    except ValueError:
        return ""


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

