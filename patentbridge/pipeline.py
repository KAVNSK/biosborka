"""One run function used by the CLI and the API."""

from __future__ import annotations

import json
from pathlib import Path

from patentbridge.bundle import _number, apply_markush_choice, build_bundle, discover_inputs, validate_with_role5
from patentbridge.config import ROOT, Settings, load_scheme
from patentbridge.cspe_runner import run_cspe
from patentbridge.docx_export import write_docx
from patentbridge.draft import numbers_outside_bundle, rewrite_formula_text, write_draft
from patentbridge.families import refine_families
from patentbridge.images import annotate_images, canonical_structure, extract_structure_images, prepare_ocsr, inspect_ocsr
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
    images = annotate_images(
        extract_structure_images(sources["xlsx"], output_dir / "structure_images"),
        cspe["molecules"],
        cspe_dir,
        approve_image=settings.approve_image,
    )
    _write_run_inputs(output_dir, sources, settings)
    return _publish(output_dir, cspe, images, sources, settings, ocsr_report, scheme)


def accept_user_structure(output_dir: Path, number: int, smiles: str) -> dict:
    """Add a checked structure for an image that has no SDF graph, then rebuild the draft."""

    output_dir = Path(output_dir)
    inputs_path = output_dir / "run_inputs.json"
    if not inputs_path.is_file():
        raise FileNotFoundError("У прогона нет сохранённых исходников.")
    inputs = json.loads(inputs_path.read_text(encoding="utf-8"))
    molecules_path = output_dir / "cspe" / "molecules.json"
    molecules = json.loads(molecules_path.read_text(encoding="utf-8"))
    images = json.loads((output_dir / "image_records.json").read_text(encoding="utf-8"))
    compound = int(number)
    if _has_sdf_graph(molecules, compound):
        raise ValueError(f"У соединения {compound} уже есть граф из SDF. Картинка его не заменяет.")
    if not any(item.get("compound_number") == compound for item in images):
        raise ValueError(f"Для соединения {compound} нет картинки.")
    canonical = canonical_structure(smiles)
    kept = [item for item in molecules if not (_is_user_graph(item) and _number(item) == compound)]
    kept.append(_user_molecule(compound, canonical, _next_molecule_id(kept)))
    for image in images:
        if image.get("compound_number") == compound:
            image["recognition"] = "USER_CONFIRMED"
            image["unresolved"] = False
            image["review_required"] = False
            image["smiles"] = canonical
    molecules_path.write_text(json.dumps(kept, ensure_ascii=False, indent=2), encoding="utf-8")
    sources = {key: Path(inputs[key]) for key in ("sdf", "xlsx", "bio", "synth")}
    settings = Settings(
        language=inputs.get("language") or "ru",
        api_key="",
        scheme_path=Path(inputs["scheme_path"]) if inputs.get("scheme_path") else None,
        classes_path=Path(inputs["classes_path"]) if inputs.get("classes_path") else None,
        technical_problem=inputs.get("technical_problem") or "",
        technical_result=inputs.get("technical_result") or "",
    )
    cspe = {"report": {"status": "USER_STRUCTURE"}, "molecules": kept}
    previous = output_dir / "run_report.json"
    ocsr_report = {"status": "OCSR_NOT_CONFIGURED", "reason": ""}
    if previous.is_file():
        stored = json.loads(previous.read_text(encoding="utf-8"))
        ocsr_report = {"status": stored.get("ocsr") or ocsr_report["status"], "reason": stored.get("ocsr_detail") or ""}
    return _publish(output_dir, cspe, images, sources, settings, ocsr_report, load_scheme(settings.scheme_path))


def _publish(output_dir: Path, cspe: dict, images: list, sources: dict, settings: Settings, ocsr_report: dict, scheme: dict) -> dict:
    cspe_dir = output_dir / "cspe"
    refined = refine_families(cspe["molecules"], cspe_dir)
    cspe["models"] = refined["models"]
    cspe["clusters"] = refined["clusters"]
    cspe["mcs"] = refined["mcs"]
    (cspe_dir / "molecules.json").write_text(json.dumps(cspe["molecules"], ensure_ascii=False, indent=2), encoding="utf-8")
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
    draft = write_draft(
        built["bundle"],
        settings.language,
        built["markush_slots"],
        provider=text_provider,
        cards=cards,
        problem=settings.technical_problem,
        result=settings.technical_result,
    )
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
        "cspe_status": (cspe.get("report") or {}).get("status"),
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


def _write_run_inputs(output_dir: Path, sources: dict, settings: Settings) -> None:
    payload = {
        "sdf": str(sources["sdf"]),
        "xlsx": str(sources["xlsx"]),
        "bio": str(sources["bio"]),
        "synth": str(sources["synth"]),
        "language": settings.language,
        "scheme_path": str(settings.scheme_path) if settings.scheme_path else None,
        "classes_path": str(settings.classes_path) if settings.classes_path else None,
        "technical_problem": settings.technical_problem,
        "technical_result": settings.technical_result,
    }
    (output_dir / "run_inputs.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _has_sdf_graph(molecules: list[dict], number: int) -> bool:
    for molecule in molecules:
        if _number(molecule) != number:
            continue
        if any(source.get("source_format") == "sdf" for source in molecule.get("sources") or []):
            return True
    return False


def _is_user_graph(molecule: dict) -> bool:
    return any(source.get("source_format") == "user" for source in molecule.get("sources") or [])


def _next_molecule_id(molecules: list[dict]) -> str:
    highest = 0
    for molecule in molecules:
        text = str(molecule.get("molecule_id") or "")
        if text.startswith("MOL_"):
            try:
                highest = max(highest, int(text.split("_", 1)[1]))
            except ValueError:
                continue
    return f"MOL_{highest + 1:04d}"


def _user_molecule(number: int, smiles: str, molecule_id: str) -> dict:
    from rdkit import Chem
    from rdkit.Chem import Descriptors

    molecule = Chem.MolFromSmiles(smiles)
    return {
        "valid": True,
        "canonical_smiles": smiles,
        "inchikey": Chem.MolToInchiKey(molecule),
        "exact_mass": Descriptors.ExactMolWt(molecule),
        "molecule_id": molecule_id,
        "sources": [
            {
                "source_format": "user",
                "content_type": "smiles",
                "original_compound_id": str(number),
                "metadata": {"original_properties": {"Compound_No": str(number)}},
            }
        ],
    }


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
