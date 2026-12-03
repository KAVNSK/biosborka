"""One run function used by the CLI and the API."""

from __future__ import annotations

import json
from pathlib import Path

from patentbridge.bundle import apply_markush_choice, build_bundle, discover_inputs, validate_with_role5
from patentbridge.config import ROOT, Settings, load_scheme
from patentbridge.cspe_runner import run_cspe
from patentbridge.docx_export import write_docx
from patentbridge.draft import numbers_outside_bundle, rewrite_formula_text, write_draft
from patentbridge.families import refine_families
from patentbridge.images import annotate_images, extract_structure_images, prepare_ocsr, inspect_ocsr
from patentbridge.prior_art import load_cards
from patentbridge.providers import build_provider


def run(input_dir: Path, output_dir: Path, settings: Settings | None = None, sources: dict | None = None) -> dict:
    settings = settings or Settings()
    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    _reject_bad_paths(input_dir, output_dir)
    scheme = load_scheme(settings.scheme_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    sources = sources or discover_inputs(input_dir)
    cspe_dir = output_dir / "cspe"
    ocsr_path = Path(settings.ocsr_path) if settings.ocsr_path else ROOT / "ocsr.json"
    ocsr_report = inspect_ocsr(ocsr_path, sdf_present=True)
    ocsr = prepare_ocsr(ocsr_path, sdf_present=True)
    cspe = run_cspe(
        sources["sdf"],
        cspe_dir,
        ocsr=ocsr,
        companion_files=[sources["xlsx"]] if ocsr else None,
    )
    refined = refine_families(cspe["molecules"], cspe_dir)
    cspe["models"] = refined["models"]
    cspe["clusters"] = refined["clusters"]
    cspe["mcs"] = refined["mcs"]
    images = annotate_images(
        extract_structure_images(sources["xlsx"], output_dir / "structure_images"),
        cspe["molecules"],
        cspe_dir,
        approve_image=settings.approve_image,
    )
    provider = build_provider(settings.provider, settings.resolved_key(), settings.model, settings.temperature)
    built = build_bundle(
        cspe,
        sources,
        settings,
        scheme=scheme,
        provider=provider if settings.resolved_key() else None,
        image_records=images,
    )
    errors = validate_with_role5(built["bundle"])
    if built.get("selection_error"):
        errors.append(built["selection_error"])
    text_provider = provider if settings.resolved_key() else None
    cards = load_cards()
    draft = write_draft(built["bundle"], settings.language, built["markush_slots"], provider=text_provider, cards=cards)
    draft_text = "\n".join(
        draft[key] for key in ("technical_field", "background", "summary", "detailed_description", "examples", "claims")
    )
    card_text = [f"{card['patent_id']}, {card['locator']}: {card['quote']}" for card in cards]
    unknown_numbers = numbers_outside_bundle(draft_text, built["bundle"], card_text)
    write_docx(
        output_dir / "application.docx",
        draft,
        built["bundle"],
        built["markush_slots"],
        output_dir / "figures",
        cspe_dir=cspe_dir,
        image_records=images,
    )
    (output_dir / "bundle.json").write_text(json.dumps(built["bundle"], ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "findings.json").write_text(json.dumps(built["findings"], ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "markush_slots.json").write_text(json.dumps(built["markush_slots"], ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "draft.json").write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
    report = {
        "status": "ok" if not errors and not unknown_numbers else "failed",
        "compounds": len(built["bundle"]["scientific_data"]["compounds"]),
        "cspe_status": cspe["report"].get("status"),
        "selected_markush_models": len(next(item for item in built["markush_slots"] if item["slot"] == "conservative")["models"]),
        "markush_slots": {item["slot"]: item["status"] for item in built["markush_slots"]},
        "validation_errors": errors,
        "unknown_numbers": unknown_numbers,
        "claims_status": draft["claims_status"],
        "language": draft["language"],
        "provider": provider.name,
        "model": settings.model,
        "draft_polished": bool(draft.get("polished")),
        "model_procedures": built.get("model_procedures", []),
        "provider_errors": list(getattr(provider, "errors", [])),
        "ocsr": ocsr_report["status"],
        "ocsr_detail": ocsr_report["reason"],
        "images": len(images),
        "balanced_breadth_gain": next(item["breadth_gain"] for item in built["markush_slots"] if item["slot"] == "balanced"),
        "broad_structures": sum(
            len(model.get("hypothetical") or [])
            for model in next(item for item in built["markush_slots"] if item["slot"] == "broad").get("models") or []
        ),
        "outputs": {
            "bundle": str(output_dir / "bundle.json"),
            "docx": str(output_dir / "application.docx"),
            "findings": str(output_dir / "findings.json"),
        },
    }
    (output_dir / "image_records.json").write_text(json.dumps(images, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "run_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def open_formula(output_dir: Path, markush_id: str) -> dict:
    """Open one narrow formula already stored in this folder. Chemistry is not run again."""

    output_dir = Path(output_dir)
    bundle = json.loads((output_dir / "bundle.json").read_text(encoding="utf-8"))
    slots = json.loads((output_dir / "markush_slots.json").read_text(encoding="utf-8"))
    draft = json.loads((output_dir / "draft.json").read_text(encoding="utf-8"))
    report = json.loads((output_dir / "run_report.json").read_text(encoding="utf-8"))
    error = apply_markush_choice(bundle, slots, Settings(approve_markush=True, markush_id=markush_id, language=draft.get("language") or "ru"))
    if error:
        raise ValueError(error)
    draft = rewrite_formula_text(draft, bundle, slots)
    cards = load_cards()
    draft_text = "\n".join(
        draft[key] for key in ("technical_field", "background", "summary", "detailed_description", "examples", "claims")
    )
    card_text = [f"{card['patent_id']}, {card['locator']}: {card['quote']}" for card in cards]
    unknown = numbers_outside_bundle(draft_text, bundle, card_text)
    if unknown:
        raise ValueError("В тексте формулы есть число, которого нет в бланке: " + ", ".join(unknown))
    errors = validate_with_role5(bundle)
    if errors:
        raise ValueError(errors[0])
    images_path = output_dir / "image_records.json"
    images = json.loads(images_path.read_text(encoding="utf-8")) if images_path.is_file() else []
    write_docx(
        output_dir / "application.docx",
        draft,
        bundle,
        slots,
        output_dir / "figures",
        cspe_dir=output_dir / "cspe",
        image_records=images,
    )
    (output_dir / "bundle.json").write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "draft.json").write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
    report["claims_status"] = draft["claims_status"]
    report["validation_errors"] = []
    report["unknown_numbers"] = []
    report["status"] = "ok"
    (output_dir / "run_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def _reject_bad_paths(input_dir: Path, output_dir: Path) -> None:
    source = input_dir.resolve()
    target = output_dir.resolve()
    if source == target or source in target.parents:
        raise ValueError("Папку результата нельзя класть внутрь папки с исходниками.")
    cspe_dir = target / "cspe"
    if cspe_dir.exists() and any(cspe_dir.iterdir()):
        raise FileExistsError("Папка результата уже содержит расчёт химии. Укажите новую папку.")
