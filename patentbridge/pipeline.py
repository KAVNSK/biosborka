"""One run function used by the CLI and the API."""

from __future__ import annotations

import json
import os
import re
from dataclasses import replace
from pathlib import Path

from patentbridge.bundle import _number, apply_markush_choice, build_bundle, discover_inputs, validate_with_role5
from patentbridge.config import EXPERT_SCHEME_PATH, ROOT, Settings, load_scheme
from patentbridge.cspe_runner import run_cspe
from patentbridge.docx_export import write_docx, write_review_docx
from patentbridge.draft import validate_draft_numbers, rewrite_formula_text, write_draft
from patentbridge.families import refine_families
from patentbridge.images import annotate_images, canonical_structure, extract_structure_images, prepare_ocsr, inspect_ocsr
from patentbridge.prior_art import load_cards
from patentbridge.providers import build_provider
from patentbridge.supplementary import normalize_sdf_ids
from patentbridge.gap_detector import detect_scientific_gaps
from patentbridge.markush_consolidation import propose_consolidations
from patentbridge.sar_analysis import analyze_sar
from patentbridge.synthesis_organizer import organise_syntheses
from patentbridge.prior_art_audit import audit_prior_art
from patentbridge.prior_art_review import review_prior_art
from patentbridge.claims.generator import generate_claim_package, validate_claim_package
from patentbridge.patent_writer import enrich_draft
from patentbridge.model_review import review_draft
from patentbridge.pct_claims import build_pct_claims
from patentbridge.unified_markush import fit as fit_unified, render_narrow_sheet
from patentbridge.unified_breadth import derive as derive_unified


def run(input_dir: Path, output_dir: Path, settings: Settings | None = None, sources: dict | None = None) -> dict:
    settings = settings or Settings()
    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    _reject_bad_paths(input_dir, output_dir)
    if not 0 < settings.similarity_threshold <= 1:
        raise ValueError("Similarity threshold must be in (0, 1].")
    sources = dict(sources or discover_inputs(input_dir))
    if "project_brief" in sources and settings.scheme_path is None:
        settings = replace(settings, scheme_path=EXPERT_SCHEME_PATH)
    scheme = load_scheme(settings.scheme_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    original_sdf = Path(sources["sdf"])
    normalized_sdf = normalize_sdf_ids(original_sdf, Path(sources["xlsx"]), output_dir / "normalized_inputs")
    if normalized_sdf != original_sdf:
        sources["sdf_original"] = original_sdf
        sources["sdf"] = normalized_sdf
    cspe_dir = output_dir / "cspe"
    ocsr_path = Path(settings.ocsr_path or os.environ.get("PATENTBRIDGE_OCSR_CONFIG") or ROOT / "ocsr.json")
    ocsr_report = inspect_ocsr(ocsr_path, sdf_present=True)
    ocsr = prepare_ocsr(ocsr_path, sdf_present=True)
    cspe = run_cspe(
        sources["sdf"],
        cspe_dir,
        threshold=settings.similarity_threshold,
        adaptive_markush=settings.adaptive_markush,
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
    if inputs.get("sdf_original"):
        sources["sdf_original"] = Path(inputs["sdf_original"])
    sources.update({key: Path(value) for key, value in (inputs.get("optional_sources") or {}).items()})
    settings = Settings(
        language=inputs.get("language") or "ru",
        similarity_threshold=inputs.get("similarity_threshold", 0.6),
        api_key="",
        scheme_path=Path(inputs["scheme_path"]) if inputs.get("scheme_path") else None,
        classes_path=Path(inputs["classes_path"]) if inputs.get("classes_path") else None,
        technical_problem=inputs.get("technical_problem") or "",
        technical_result=inputs.get("technical_result") or "",
        adaptive_markush=bool(inputs.get("adaptive_markush", False)),
        claims_attestations_path=Path(inputs["claims_attestations_path"]) if inputs.get("claims_attestations_path") else None,
        trusted_reviewers_path=Path(inputs["trusted_reviewers_path"]) if inputs.get("trusted_reviewers_path") else None,
        prior_art_results_path=Path(inputs["prior_art_results_path"]) if inputs.get("prior_art_results_path") else None,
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
    # CSPE has already clustered the structures and produced validated models.
    # The additional recursive family split is useful for small open series,
    # but grows prohibitively for larger organizer packages. Limit it to <=10
    # structures; for larger runs retain CSPE output and exact observed-set
    # recovery only. No chemistry algorithm or participant-3 source is changed.
    refinement_status = "SKIPPED_LARGE_INPUT"
    if settings.adaptive_markush and "models" in cspe:
        refinement_status = "ADAPTIVE_EXACT_SUBFAMILIES"
    elif len(cspe.get("molecules") or []) <= 10:
        refined = refine_families(cspe["molecules"], cspe_dir, threshold=settings.similarity_threshold)
        cspe["models"] = refined["models"]
        cspe["clusters"] = refined["clusters"]
        cspe["mcs"] = refined["mcs"]
        refinement_status = "COMPLETED_SMALL_INPUT"
    else:
        refinement_status = "CSPE_OUTPUT_USED_NO_SECOND_PASS"
    cspe.setdefault("models", [])
    cspe.setdefault("clusters", [])
    cspe.setdefault("mcs", [])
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
    draft_base = write_draft(
        built["bundle"],
        settings.language,
        built["markush_slots"],
        provider=text_provider,
        cards=cards,
        problem=settings.technical_problem,
        result=settings.technical_result,
    )
    v22 = _build_v22_artifacts(
        built["bundle"], built["markush_slots"], draft_base, cards, cspe_dir,
        settings, built["findings"],
    )
    draft = v22["draft"]
    translation = None
    if settings.language == "en":
        from patentbridge.translation import translate_english_draft

        translation = translate_english_draft(draft, provider)
        if translation["remaining"]:
            draft["detailed_description"] += "\n\nSome source passages still require English translation."
    model_review = review_draft(built["bundle"], draft, v22["gap_report"], provider)
    card_text = [f"{card['patent_id']}, {card['locator']}: {card['quote']}" for card in cards]
    unknown_numbers, number_errors = validate_draft_numbers(draft, built["bundle"], v22["claims_generated"].get("package"), card_text)
    errors.extend(number_errors)
    unified = _publish_unified(output_dir, cspe["molecules"])
    narrow = _read_optional_json(output_dir / "unified_narrow.json", dict)[0]
    pct = _publish_pct(output_dir, v22, built["bundle"], narrow, settings.language)
    if imported_prior_art := v22["prior_art_report"].get("imported_results"):
        previous = _reuse_prior_recommendations(output_dir, v22["prior_art_report"])
        if previous is None or (provider.name != "none" and previous.get("status") != "REVIEW_REQUIRED"):
            v22["prior_art_report"]["model_recommendations"] = review_prior_art(imported_prior_art, provider)
    write_docx(
        output_dir / "application.docx",
        draft,
        built["bundle"],
        built["markush_slots"],
        output_dir / "figures",
        cspe_dir=cspe_dir,
        image_records=images,
        unified=narrow,
        pct_claims=pct,
    )
    public_text = _docx_text(output_dir / "application.docx")
    leaked_codes = sorted(set(re.findall(r"\bISM\d+\b", public_text, flags=re.IGNORECASE)))
    leaked_ic50 = bool(re.search(r"IC50\s*(?:[:=]\s*)?\d+(?:[.,]\d+)?\s*(?:nM|нМ|µM|мкМ)", public_text, flags=re.IGNORECASE))
    if leaked_codes:
        errors.append("Публичный DOCX содержит внутренние коды: " + ", ".join(leaked_codes))
    if leaked_ic50:
        errors.append("Публичный DOCX содержит точное численное значение IC50.")

    (output_dir / "bundle.json").write_text(json.dumps(built["bundle"], ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "findings.json").write_text(json.dumps(built["findings"], ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "markush_slots.json").write_text(json.dumps(built["markush_slots"], ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "draft.json").write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "model_review.json").write_text(json.dumps(model_review, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_v22_jsons(output_dir, v22)

    gap_status = v22["gap_report"].get("status")
    scientific_review_required = bool(
        built["findings"] or built["bundle"].get("unresolved_relationships")
        or gap_status in {"BLOCKED", "REVIEW_REQUIRED"}
        or draft["claims_status"] in {"BLOCKED", "REVIEW_REQUIRED"}
    )
    report = {
        "status": "ok" if not errors and not unknown_numbers else "failed",
        "publication_status": "DRAFT_REQUIRES_REVIEW",
        "scientific_status": "REVIEW_REQUIRED" if scientific_review_required else "NO_FLAGGED_GAPS",
        "markush_covered_compounds": len({cid for m in next(x for x in built["markush_slots"] if x["slot"] == "conservative")["models"] for cid in m["covered_compound_ids"]}),
        "compounds": len(built["bundle"]["scientific_data"]["compounds"]),
        "cspe_status": (cspe.get("report") or {}).get("status"),
        "markush_refinement": refinement_status,
        "similarity_threshold": settings.similarity_threshold,
        "adaptive_markush": settings.adaptive_markush,
        "selected_markush_models": len(next(item for item in built["markush_slots"] if item["slot"] == "conservative")["models"]),
        "markush_slots": {item["slot"]: item["status"] for item in built["markush_slots"]},
        "unified_markush": unified,
        "validation_errors": errors,
        "unknown_numbers": unknown_numbers,
        "claims_status": draft["claims_status"],
        "claims_validation_status": v22["claims_validation"].get("status"),
        "claims_export_ready": bool((v22["claims_validation"].get("regulatory") or {}).get("export_ready")),
        "claims_candidates": len(pct["claims"]) if pct else len(v22["claims_generated"].get("candidate_texts") or []),
        "claims_profile": pct["profile"] if pct else "RU",
        "claims_attestation_template_items": len(v22["claims_validation"].get("attestation_template") or []),
        "claims_attestations_supplied": v22["claims_validation"].get("attestations_supplied", 0),
        "language": draft["language"],
        "provider": provider.name,
        "model": settings.model,
        "draft_polished": bool(draft.get("polished")),
        "english_translation": translation,
        "model_procedures": built.get("model_procedures", []),
        "provider_errors": list(getattr(provider, "errors", [])),
        "model_review_status": model_review["status"],
        "model_review_items": len(model_review.get("issues") or []),
        "ocsr": ocsr_report["status"],
        "ocsr_detail": ocsr_report["reason"],
        "images": len(images),
        "synthesis_records": len(built["bundle"]["scientific_data"]["syntheses"]),
        "assay_counts": {
            assay_id: sum(1 for item in built["bundle"]["scientific_data"]["results"] if item.get("assay_id") == assay_id and item.get("availability") == "PRESENT")
            for assay_id in ("usp1_enzymatic", "cell_proliferation", "herg")
        },
        "pk_compounds": len({item["compound_id"] for item in built["bundle"]["scientific_data"]["results"] if item.get("assay_id") == "pk_oral_rat" and item.get("availability") == "PRESENT"}),
        "public_redaction": {"internal_codes_leaked": leaked_codes, "exact_ic50_leaked": leaked_ic50},
        "balanced_breadth_gain": next(item["breadth_gain"] for item in built["markush_slots"] if item["slot"] == "balanced"),
        "broad_structures": sum(
            len(model.get("hypothetical") or [])
            for model in next(item for item in built["markush_slots"] if item["slot"] == "broad").get("models") or []
        ),
        "scientific_gap_counts": v22["gap_report"].get("counts"),
        "markush_merge_candidates": len(v22["consolidation"].get("candidates") or []),
        "shared_synthesis_methods": (v22["synthesis_organization"].get("statistics") or {}).get("unique_shared_methods", 0),
        "synthesis_deduplicated_occurrences": (v22["synthesis_organization"].get("statistics") or {}).get("deduplicated_occurrences", 0),
        "sar_paired_compounds": (v22["sar_report"].get("paired_assay_correlation") or {}).get("n_paired_compounds", 0),
        "prior_art_status": v22["prior_art_report"].get("status"),
        "outputs": {
            "bundle": str(output_dir / "bundle.json"),
            "docx": str(output_dir / "application.docx"),
            "findings": str(output_dir / "findings.json"),
            "scientific_review": str(output_dir / "scientific_review.docx"),
            "claims_sidecar": str(output_dir / "claims_sidecar.json"),
            "claims_validation": str(output_dir / "claims_validation.json"),
            "claims_attestation_template": str(output_dir / "claims_attestation_template.json"),
            "scientific_gap_report": str(output_dir / "scientific_gap_report.json"),
            "markush_consolidation": str(output_dir / "markush_consolidation.json"),
            "synthesis_organization": str(output_dir / "synthesis_organization.json"),
            "sar_report": str(output_dir / "sar_report.json"),
            "prior_art_audit": str(output_dir / "prior_art_audit.json"),
            "model_review": str(output_dir / "model_review.json"),
        },
    }
    (output_dir / "image_records.json").write_text(json.dumps(images, ensure_ascii=False, indent=2), encoding="utf-8")
    write_review_docx(
        output_dir / "scientific_review.docx", built["bundle"], built["findings"], report,
        gap_report=v22["gap_report"], claims_validation=v22["claims_validation"],
        consolidation=v22["consolidation"], sar_report=v22["sar_report"],
        prior_art_report=v22["prior_art_report"], synthesis_organization=v22["synthesis_organization"],
    )
    (output_dir / "publication_policy.json").write_text(json.dumps({
        "internal_codes": "REDACT",
        "usp1_ic50": "CATEGORY_ONLY",
        "mda_mb_436_ic50": "CATEGORY_ONLY",
        "herg_ic50": "CATEGORY_ONLY_FOR_PROJECT_COMPOUNDS",
        "herg_controls": "EXACT_VALUES_ALLOWED",
        "pk": "EXACT_VALUES_WITH_UNITS_ALLOWED",
        "claims": "REVIEW_GATE_REQUIRED; NO_AUTOMATIC_LEGAL_APPROVAL",
        "raw_smiles": "INTERNAL_ONLY; PUBLIC_DOCX_USES_DRAWINGS_AND_CAUTIOUS_FRAGMENT_LABELS",
        "prior_art": v22["prior_art_report"]["status"],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "run_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report



def _publish_unified(output_dir: Path, molecules: list[dict]) -> dict:
    records = [row for row in molecules if row.get("canonical_smiles")]
    if not records:
        return {"status": "NO_STRUCTURES"}
    figure_dir = output_dir / "figures" / "unified"
    figure_dir.mkdir(parents=True, exist_ok=True)
    for mode in ("narrow", "medium", "broad"):
        for suffix in ("png", "json"):
            (output_dir / f"unified_{mode}.{suffix}").unlink(missing_ok=True)
    narrow = fit_unified(records, figure_dir, "unified")["families"][0]
    models = [("narrow", "Узкая", narrow)]
    summary = {"status": narrow["status"], "observed": narrow["coverage"], "variants": {}}
    if narrow["status"] == "EXACT_SHARED_TEMPLATE":
        try:
            medium, broad = derive_unified(narrow)
        except ValueError as exc:
            summary["breadth_error"] = str(exc)
        else:
            models.extend((("medium", "Средняя", medium), ("broad", "Широкая", broad)))
    for key, title, model in models:
        (output_dir / f"unified_{key}.json").write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")
        render_narrow_sheet(output_dir / f"unified_{key}.png", "единая серия", model, title)
        summary["variants"][key] = {"total": len(model["allowed"]), "hypotheses": len(model.get("hypotheses", {}))}
    return summary


def _read_optional_json(path: Path | None, expected_type, key: str | None = None):
    if path is None:
        return expected_type(), None
    path = Path(path)
    if not path.is_file():
        return expected_type(), f"Файл не найден: {path}"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return expected_type(), f"Не удалось прочитать {path}: {exc}"
    if key and isinstance(payload, dict):
        payload = payload.get(key, [])
    if not isinstance(payload, expected_type):
        return expected_type(), f"Ожидался тип {expected_type.__name__} в {path}"
    return payload, None


def _publish_pct(output_dir, artifacts, bundle, narrow, language):
    if language != "en":
        return None
    pct = build_pct_claims(narrow, bundle)
    if pct["claims"]:
        artifacts["draft"]["claims"] = "\n".join(claim["text"] for claim in pct["claims"])
    else:
        artifacts["draft"]["claims"] = "English claims blocked: " + " ".join(pct["errors"])
    artifacts["draft"]["claims_status"] = pct["status"]
    artifacts["claims_validation"] = pct
    prior_art = artifacts["prior_art_report"]
    prior_art["claim_review"] = [
        {"claim_number": claim["number"], "assessment": "PENDING_HUMAN_REVIEW",
         "candidate_publications": [hit["publication_id"] for hit in
                                    prior_art.get("imported_results", {}).get("hits", [])]}
        for claim in pct["claims"]
    ]
    (output_dir / "pct_claims.json").write_text(json.dumps(pct, ensure_ascii=False, indent=2), encoding="utf-8")
    return pct


def _build_v22_artifacts(bundle, markush_slots, draft_base, cards, cspe_dir, settings, upstream_findings):
    synthesis_organization = organise_syntheses(bundle.get("scientific_data", {}).get("syntheses", []))
    consolidation = propose_consolidations(
        markush_slots, bundle,
        json.loads((Path(cspe_dir) / "molecules.json").read_text(encoding="utf-8")) if (Path(cspe_dir) / "molecules.json").is_file() else [],
        render_dir=Path(cspe_dir).parent / "figures" / "consolidation",
    )
    gap_report = detect_scientific_gaps(bundle, upstream_findings)
    sar_report = analyze_sar(bundle)
    claims_generated = generate_claim_package(bundle, markush_slots, settings.language)
    attestations, attestation_error = _read_optional_json(settings.claims_attestations_path, list, "attestations")
    trusted_reviewers, reviewer_error = _read_optional_json(settings.trusted_reviewers_path, list, "trusted_reviewers")
    draft_preview = enrich_draft(draft_base, bundle, markush_slots, synthesis_organization, claims_generated, {}, settings.language)
    claims_validation = validate_claim_package(bundle, claims_generated, draft_preview, attestations, trusted_reviewers)
    input_errors = [item for item in (attestation_error, reviewer_error) if item]
    if input_errors:
        claims_validation["input_errors"] = input_errors
        claims_validation["status"] = "REVIEW_REQUIRED"
    prior_art_report = audit_prior_art(cards or [], bundle, claims_generated.get("package"))
    if settings.language == "en":
        prior_art_report["jurisdiction_profile"] = "PCT_EN"
    if settings.prior_art_results_path:
        imported, import_error = _read_optional_json(settings.prior_art_results_path, dict)
        hits = imported.get("hits")
        if (import_error or imported.get("status") not in {"IMPORTED_CANDIDATES", "NO_HITS_IN_IMPORTED_FILE"}
                or not isinstance(hits, list)
                or any(not isinstance(hit, dict) or not hit.get("publication_id") for hit in hits)):
            prior_art_report["input_issues"].append(import_error or "Expected a prior-art-import report.")
            prior_art_report["status"] = "IMPORT_ERROR"
        else:
            prior_art_report["imported_results"] = imported
            prior_art_report["status"] = imported["status"] + "_NO_NOVELTY_OPINION"
    draft = enrich_draft(
        draft_base, bundle, markush_slots, synthesis_organization,
        claims_generated, claims_validation, settings.language,
    )
    return {
        "draft": draft,
        "synthesis_organization": synthesis_organization,
        "consolidation": consolidation,
        "gap_report": gap_report,
        "sar_report": sar_report,
        "claims_generated": claims_generated,
        "claims_validation": claims_validation,
        "prior_art_report": prior_art_report,
    }


def _reuse_prior_recommendations(output_dir: Path, current: dict) -> dict | None:
    previous, _ = _read_optional_json(output_dir / "prior_art_audit.json", dict)
    review = previous.get("model_recommendations")
    if isinstance(review, dict) and previous.get("imported_results") == current.get("imported_results"):
        current["model_recommendations"] = review
        return review
    return None


def _write_v22_jsons(output_dir: Path, artifacts: dict) -> None:
    package = artifacts["claims_generated"].get("package")
    payloads = {
        "claims_sidecar.json": package or (
            artifacts["claims_validation"] if artifacts["claims_validation"].get("profile") == "PCT_EN"
            else {"status": artifacts["claims_generated"].get("status"), "message": artifacts["claims_generated"].get("message")}),
        "claims_validation.json": artifacts["claims_validation"],
        "claims_attestation_template.json": artifacts["claims_validation"].get("attestation_template") or [],
        "scientific_gap_report.json": artifacts["gap_report"],
        "markush_consolidation.json": artifacts["consolidation"],
        "synthesis_organization.json": artifacts["synthesis_organization"],
        "sar_report.json": artifacts["sar_report"],
        "prior_art_audit.json": artifacts["prior_art_report"],
    }
    for name, payload in payloads.items():
        (Path(output_dir) / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

def _docx_text(path: Path) -> str:
    from docx import Document
    document = Document(str(path))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.extend(cell.text for cell in row.cells)
    return "\n".join(parts)


def _write_run_inputs(output_dir: Path, sources: dict, settings: Settings) -> None:
    payload = {
        "sdf": str(sources["sdf"]),
        "sdf_original": str(sources.get("sdf_original") or sources["sdf"]),
        "xlsx": str(sources["xlsx"]),
        "bio": str(sources["bio"]),
        "synth": str(sources["synth"]),
        "optional_sources": {
            key: str(value)
            for key, value in sources.items()
            if key not in {"sdf", "sdf_original", "xlsx", "bio", "synth"}
        },
        "language": settings.language,
        "scheme_path": str(settings.scheme_path) if settings.scheme_path else None,
        "classes_path": str(settings.classes_path) if settings.classes_path else None,
        "technical_problem": settings.technical_problem,
        "technical_result": settings.technical_result,
        "similarity_threshold": settings.similarity_threshold,
        "adaptive_markush": settings.adaptive_markush,
        "claims_attestations_path": str(settings.claims_attestations_path) if settings.claims_attestations_path else None,
        "trusted_reviewers_path": str(settings.trusted_reviewers_path) if settings.trusted_reviewers_path else None,
        "prior_art_results_path": str(settings.prior_art_results_path.resolve()) if settings.prior_art_results_path else None,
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


def open_formula(output_dir: Path, markush_id: str, approve: bool = False) -> dict:
    """Select an existing narrow formula and rebuild only v2.2 review artifacts; CSPE is not rerun."""

    output_dir = Path(output_dir)
    bundle = json.loads((output_dir / "bundle.json").read_text(encoding="utf-8"))
    slots = json.loads((output_dir / "markush_slots.json").read_text(encoding="utf-8"))
    report = json.loads((output_dir / "run_report.json").read_text(encoding="utf-8"))
    inputs_path = output_dir / "run_inputs.json"
    run_inputs = json.loads(inputs_path.read_text(encoding="utf-8")) if inputs_path.is_file() else {}
    language = run_inputs.get("language") or report.get("language") or "ru"
    if language == "en":
        raise ValueError("Английский пункт строится из единой узкой формулы. Выбор семейного кандидата доступен для русского профиля.")
    settings = Settings(
        language=language,
        approve_markush=bool(approve),
        markush_id=markush_id,
        technical_problem=run_inputs.get("technical_problem") or "",
        technical_result=run_inputs.get("technical_result") or "",
        claims_attestations_path=Path(run_inputs["claims_attestations_path"]) if run_inputs.get("claims_attestations_path") else None,
        trusted_reviewers_path=Path(run_inputs["trusted_reviewers_path"]) if run_inputs.get("trusted_reviewers_path") else None,
        prior_art_results_path=Path(run_inputs["prior_art_results_path"]) if run_inputs.get("prior_art_results_path") else None,
    )
    error = apply_markush_choice(bundle, slots, settings)
    if error:
        raise ValueError(error)
    cards = load_cards()
    draft_base = write_draft(bundle, language, slots, cards=cards, problem=settings.technical_problem, result=settings.technical_result)
    cspe_dir = output_dir / "cspe"
    upstream_findings_path = output_dir / "findings.json"
    upstream_findings = json.loads(upstream_findings_path.read_text(encoding="utf-8")) if upstream_findings_path.is_file() else []
    v22 = _build_v22_artifacts(bundle, slots, draft_base, cards, cspe_dir, settings, upstream_findings)
    _reuse_prior_recommendations(output_dir, v22["prior_art_report"])
    draft = v22["draft"]
    card_text = [f"{card['patent_id']}, {card['locator']}: {card['quote']}" for card in cards]
    unknown, number_errors = validate_draft_numbers(draft, bundle, v22["claims_generated"].get("package"), card_text)
    errors = validate_with_role5(bundle) + number_errors
    if errors:
        raise ValueError(errors[0])
    images_path = output_dir / "image_records.json"
    images = json.loads(images_path.read_text(encoding="utf-8")) if images_path.is_file() else []
    narrow = _read_optional_json(output_dir / "unified_narrow.json", dict)[0]
    write_docx(output_dir / "application.docx", draft, bundle, slots, output_dir / "figures", cspe_dir=cspe_dir,
               image_records=images, unified=narrow)
    public_text = _docx_text(output_dir / "application.docx")
    leaked_codes = sorted(set(re.findall(r"\bISM\d+\b", public_text, flags=re.IGNORECASE)))
    leaked_ic50 = bool(re.search(r"IC50\s*(?:[:=]\s*)?\d+(?:[.,]\d+)?\s*(?:nM|нМ|µM|мкМ)", public_text, flags=re.IGNORECASE))
    if leaked_codes or leaked_ic50:
        raise ValueError("Публичный DOCX не прошёл контроль конфиденциальности.")

    (output_dir / "bundle.json").write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "draft.json").write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_v22_jsons(output_dir, v22)
    report["claims_status"] = draft["claims_status"]
    report["claims_validation_status"] = v22["claims_validation"].get("status")
    report["claims_export_ready"] = bool((v22["claims_validation"].get("regulatory") or {}).get("export_ready"))
    report["claims_candidates"] = len(v22["claims_generated"].get("candidate_texts") or [])
    report["claims_profile"] = "RU"
    report["claims_attestation_template_items"] = len(v22["claims_validation"].get("attestation_template") or [])
    report["claims_attestations_supplied"] = v22["claims_validation"].get("attestations_supplied", 0)
    report["scientific_gap_counts"] = v22["gap_report"].get("counts")
    report["markush_merge_candidates"] = len(v22["consolidation"].get("candidates") or [])
    report["shared_synthesis_methods"] = (v22["synthesis_organization"].get("statistics") or {}).get("unique_shared_methods", 0)
    report["synthesis_deduplicated_occurrences"] = (v22["synthesis_organization"].get("statistics") or {}).get("deduplicated_occurrences", 0)
    report["sar_paired_compounds"] = (v22["sar_report"].get("paired_assay_correlation") or {}).get("n_paired_compounds", 0)
    report["prior_art_status"] = v22["prior_art_report"].get("status")
    report["public_redaction"] = {"internal_codes_leaked": leaked_codes, "exact_ic50_leaked": leaked_ic50}
    report["validation_errors"] = errors
    report["unknown_numbers"] = unknown
    report["status"] = "ok" if not unknown else "failed"
    write_review_docx(
        output_dir / "scientific_review.docx", bundle, upstream_findings, report,
        gap_report=v22["gap_report"], claims_validation=v22["claims_validation"],
        consolidation=v22["consolidation"], sar_report=v22["sar_report"],
        prior_art_report=v22["prior_art_report"], synthesis_organization=v22["synthesis_organization"],
    )
    (output_dir / "run_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"status": report["status"], "claims_status": draft["claims_status"], "claims_validation_status": v22["claims_validation"].get("status"), "markush_id": markush_id}

def _reject_bad_paths(input_dir: Path, output_dir: Path) -> None:
    source = input_dir.resolve()
    target = output_dir.resolve()
    if source == target or source in target.parents:
        raise ValueError("Папку результата нельзя класть внутрь папки с исходниками.")
    cspe_dir = target / "cspe"
    if cspe_dir.exists() and any(cspe_dir.iterdir()):
        raise FileExistsError("Папка результата уже содержит расчёт химии. Укажите новую папку.")
