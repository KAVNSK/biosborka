"""Generate conservative claim candidates from the selected exact Markush model."""

from __future__ import annotations

import json
from pathlib import Path

from patentbridge.chemistry_naming import variable_definitions
from patentbridge.claims.validate_claims import validate as run_claim_schema_validation
from patentbridge.claims.validate_regulatory import digest, evaluate


def _unique(values):
    return list(dict.fromkeys(value for value in (values or []) if value))


def _model_variables(model: dict) -> dict:
    values = {}
    for key in ("x_variants", "y_variants", "r_variants"):
        for variant_id, smiles in (model.get(key) or {}).items():
            values[str(variant_id)] = [str(smiles)]
    for row in model.get("allowed_linkers") or []:
        variant_id = str(row.get("variant_id") or "L")
        values[variant_id] = [str(row.get("linker_smiles") or "")]
    return {key: value for key, value in values.items() if value and value[0]}


def _combination_text(model: dict) -> str:
    rows = model.get("allowed_combinations") or model.get("allowed_linkers") or []
    if not rows:
        return ""
    labels = []
    for row in rows:
        parts = [str(row[key]) for key in ("x_id", "y_id", "r_id", "variant_id") if row.get(key)]
        if parts:
            labels.append("/".join(parts))
    return "; ".join(dict.fromkeys(labels))


def _model_claim_text(number: int, figure_number: int, model: dict) -> str:
    strategy = model.get("strategy")
    variables = []
    for key, prefix in (("x_variants", "X"), ("y_variants", "Y"), ("r_variants", "R")):
        if model.get(key):
            variables.append(prefix)
    if model.get("allowed_linkers"):
        variables.append("L")
    variable_text = ", ".join(variables) if variables else "переменные фрагменты"
    combinations = _combination_text(model)
    restriction = f" Допустимые сочетания переменных: {combinations}." if combinations else ""
    return (f"{number}. Химическое соединение общей формулы {figure_number}, приведённой ниже, "
            f"в которой {variable_text} представляют собой структурные фрагменты, определённые в таблице настоящего пункта." + restriction)


def _specific_claim_text(number: int, parent_number: int, compound_number: str) -> str:
    return f"{number}. Соединение по п. {parent_number}, характеризующееся приведённой ниже структурной формулой соединения № {compound_number}."


def _claim_base(claim_id: str, number: int, claim_type: str, text: str, feature_id: str,
                markush_id: str | None = None, parent_ids=None, compound_ids=None,
                formula_check="N/A", constraint_check="N/A", subset_check="N/A", nonempty_check="N/A",
                cross_section_check="UNKNOWN", text_check="UNKNOWN", external_evidence=None,
                reference_claim_ids=None, legal_form_check="UNKNOWN", unity_check=None) -> dict:
    row = {
        "id": claim_id,
        "number": number,
        "type": claim_type,
        "parent_ids": list(parent_ids or []),
        "markush_id": markush_id,
        "text": text,
        "restrictions": [],
        "feature_ids": [feature_id],
        "compound_ids": list(compound_ids or []),
        "formula_check": formula_check,
        "constraint_check": constraint_check,
        "subset_check": subset_check,
        "nonempty_check": nonempty_check,
        "cross_section_check": cross_section_check,
        "text_check": text_check,
        "external_check_evidence_ids": _unique(external_evidence),
        "dependency_mode": "SINGLE" if parent_ids else "NONE",
        "reference_claim_ids": list(reference_claim_ids or []),
        "legal_form_check": legal_form_check,
    }
    if unity_check is not None:
        row["unity_check"] = unity_check
    return row


def _individual_claim_text(number: int, compound_number: str) -> str:
    return f"{number}. Химическое соединение, характеризующееся приведённой ниже структурной формулой соединения № {compound_number}."


def _project_brief_evidence(data: dict) -> tuple[dict | None, str]:
    brief = next((item for item in data.get("evidence", []) if item.get("id") == "E-PROJECT-BRIEF"), None)
    return brief, str((brief or {}).get("original_text") or "").lower()


def generate_claim_package(bundle: dict, markush_slots: list[dict], language: str = "ru") -> dict:
    """Generate a reviewable structural claim tree without expanding observed chemistry.

    All exact narrow Markush models are retained as alternative independent
    candidates when no model is selected. Each model receives dependent claims
    only for compounds it exactly covers. Confirmed structures outside every
    narrow model are represented as separate individual-compound candidates
    (not added to any Markush family). Composition/use claims are explicitly
    proposal-only and require human review.
    """
    if language != "ru":
        return {
            "status": "UNSUPPORTED_LANGUAGE_PROFILE", "package": None,
            "candidate_texts": [],
            "message": "Для Claims v0.2.1 и регуляторного release gate настроен только профиль RU/Rospatent. English claims не генерируются автоматически.",
        }

    data = bundle.get("scientific_data", {})
    conservative = next((item for item in markush_slots if item.get("slot") == "conservative"), {})
    available_models = list(conservative.get("models") or [])
    selected_id = bundle.get("selected_markush_id")
    if selected_id:
        models = [item for item in available_models if item.get("id") == selected_id]
    else:
        models = available_models

    markush_records = {item.get("id"): item for item in data.get("markush", [])}
    compounds = {item.get("id"): item for item in data.get("compounds", [])}
    claims: list[dict] = []
    features: list[dict] = []
    sidecar_models: list[dict] = []
    claim_texts: list[dict] = []
    next_number = 1

    # Keep a union only for identifying structures that are not represented by
    # any exact narrow model. This does not merge models or create new variants.
    globally_covered = {
        cid for model in available_models for cid in (model.get("covered_compound_ids") or [])
    }

    for model in models:
        markush_id = model.get("id")
        figure_number = next((index for index, candidate in enumerate(available_models, start=1) if candidate.get("id") == markush_id), 1)
        record = markush_records.get(markush_id)
        if not record:
            continue
        variables = _model_variables(model)
        sidecar_models.append({
            "markush_id": markush_id,
            # EXTERNAL preserves the explicit CSPE coupling; no Cartesian product.
            "mode": "EXTERNAL",
            "variables": variables,
            "evidence_ids": _unique(record.get("evidence_ids")),
        })
        root_id = f"CL{next_number:02d}"
        feature_id = f"F{next_number:02d}"
        parent_claim_number = next_number
        covered = list(model.get("covered_compound_ids") or [])
        model_validation = model.get("validation") or {}
        exact = bool(model_validation.get("exact_set_match")) and not model_validation.get("missing_molecules") and not model_validation.get("extra_molecules") and not model_validation.get("provenance_errors")
        combos = model.get("allowed_combinations") or model.get("allowed_linkers") or []
        combo_valid = bool(combos)
        if model.get("strategy") in {"MULTI_REGION", "RECURSIVE_MULTI_REGION"}:
            for combo in combos:
                for field, key in (("x_id", "x_variants"), ("y_id", "y_variants"), ("r_id", "r_variants")):
                    if combo.get(field) and combo[field] not in (model.get(key) or {}):
                        combo_valid = False
        text = _model_claim_text(next_number, figure_number, model)
        claims.append(_claim_base(
            root_id, next_number, "COMPOUND_GENUS", text, feature_id, markush_id=markush_id,
            formula_check="PASS" if exact else "FAIL",
            constraint_check="PASS" if combo_valid else "UNKNOWN",
            nonempty_check="PASS" if covered else "FAIL",
            external_evidence=record.get("evidence_ids"),
            unity_check="UNKNOWN" if len(models) > 1 else None,
        ))
        feature_evidence = list(record.get("evidence_ids") or [])
        for cid in covered:
            feature_evidence.extend(compounds.get(cid, {}).get("evidence_ids") or [])
        features.append({
            "id": feature_id, "claim_id": root_id, "type": "STRUCTURE",
            "text": f"Структурная формула {markush_id}; точное восстановление только исходных соединений по разрешённым сочетаниям.",
            "evidence_ids": _unique(feature_evidence), "assertion_ids": [],
            "disclosure_check": "PASS" if exact else "UNKNOWN",
            "semantic_check": "PASS" if exact and combo_valid else "UNKNOWN",
            "scope_review": "UNKNOWN",
        })
        claim_texts.append({
            "id": root_id, "number": next_number, "type": "COMPOUND_GENUS", "markush_id": markush_id,
            "text": text, "status_hint": "REVIEW", "formula_number": figure_number,
            "covered_compound_ids": covered,
        })
        next_number += 1

        # A dependent claim is generated for each observed member of this model,
        # whether or not a model was selected. No unobserved combination is added.
        for cid in covered:
            compound = compounds.get(cid)
            if not compound:
                continue
            original_ids = compound.get("original_ids") or []
            patent_number = str(original_ids[1]) if len(original_ids) > 1 else str(original_ids[0])
            child_id = f"CL{next_number:02d}"
            child_feature_id = f"F{next_number:02d}"
            child_text = _specific_claim_text(next_number, parent_claim_number, patent_number)
            compound_evidence = _unique(compound.get("evidence_ids"))
            identity_ok = compound.get("identity") == "CONFIRMED"
            claims.append(_claim_base(
                child_id, next_number, "COMPOUND_SPECIFIC", child_text, child_feature_id,
                markush_id=markush_id, parent_ids=[root_id], compound_ids=[cid],
                formula_check="PASS" if identity_ok else "UNKNOWN",
                constraint_check="PASS" if combo_valid else "UNKNOWN",
                subset_check="PASS" if cid in covered else "FAIL",
                nonempty_check="PASS",
                external_evidence=compound_evidence,
            ))
            features.append({
                "id": child_feature_id, "claim_id": child_id, "type": "STRUCTURE",
                "text": f"Индивидуальная структура соединения № {patent_number}; членство ограничено точной узкой моделью {markush_id}.",
                "evidence_ids": compound_evidence, "assertion_ids": [],
                "disclosure_check": "PASS" if identity_ok else "UNKNOWN",
                "semantic_check": "PASS" if identity_ok and cid in covered else "UNKNOWN",
                "scope_review": "UNKNOWN",
            })
            claim_texts.append({
                "id": child_id, "number": next_number, "type": "COMPOUND_SPECIFIC", "markush_id": markush_id,
                "text": child_text, "status_hint": "REVIEW", "formula_number": figure_number,
                "covered_compound_ids": [cid],
            })
            next_number += 1

    # Structures that no narrow Markush model reconstructs are kept as separate
    # individual-structure candidates. In the 0.60 organizer set these are C12/C16.
    standalone_compounds = [
        item for item in data.get("compounds", [])
        if item.get("id") not in globally_covered
    ]
    for compound in standalone_compounds:
        original_ids = compound.get("original_ids") or []
        patent_number = str(original_ids[1]) if len(original_ids) > 1 else str(original_ids[0])
        claim_id = f"CL{next_number:02d}"
        feature_id = f"F{next_number:02d}"
        text = _individual_claim_text(next_number, patent_number)
        evidence_ids = _unique(compound.get("evidence_ids"))
        identity_ok = compound.get("identity") == "CONFIRMED"
        claims.append(_claim_base(
            claim_id, next_number, "COMPOUND_SPECIFIC", text, feature_id,
            markush_id=None, compound_ids=[compound["id"]],
            formula_check="PASS" if identity_ok else "UNKNOWN",
            constraint_check="PASS", subset_check="PASS", nonempty_check="PASS",
            external_evidence=evidence_ids, unity_check="UNKNOWN",
        ))
        features.append({
            "id": feature_id, "claim_id": claim_id, "type": "STRUCTURE",
            "text": f"Индивидуальная структура соединения № {patent_number}, подтверждённая исходной структурной записью; к узким моделям Маркуша не отнесена.",
            "evidence_ids": evidence_ids, "assertion_ids": [],
            "disclosure_check": "PASS" if identity_ok else "UNKNOWN",
            "semantic_check": "PASS" if identity_ok else "UNKNOWN",
            "scope_review": "UNKNOWN",
        })
        claim_texts.append({
            "id": claim_id, "number": next_number, "type": "COMPOUND_SPECIFIC", "markush_id": None,
            "text": text, "status_hint": "REVIEW", "formula_number": None,
            "covered_compound_ids": [compound["id"]], "standalone_structure": True,
        })
        next_number += 1

    brief, brief_text = _project_brief_evidence(data)
    brief_ids = [brief["id"]] if brief else []
    synthesized = {item["compound_id"] for item in data.get("syntheses", []) if item.get("procedure")}
    measured = {item["compound_id"] for item in data.get("results", [])
                if item.get("availability") == "PRESENT" and item.get("assay_id") == "usp1_enzymatic"}
    proposal_anchor = next((item for item in claim_texts if item["type"] == "COMPOUND_SPECIFIC"
                            and set(item["covered_compound_ids"]) & synthesized & measured), None)
    references = [proposal_anchor["id"]] if proposal_anchor else []
    reference_phrase = f"п. {proposal_anchor['number']}" if proposal_anchor else ""

    # The source brief explicitly asks for compositions and oncology use. These
    # remain proposal-only: no formulation or clinical efficacy is inferred.
    if references and "компози" in brief_text:
        claim_id = f"CL{next_number:02d}"
        feature_id = f"F{next_number:02d}"
        text = f"{next_number}. Фармацевтическая композиция, содержащая соединение по {reference_phrase} и фармацевтически приемлемый носитель."
        claims.append(_claim_base(
            claim_id, next_number, "COMPOSITION", text, feature_id,
            external_evidence=brief_ids, reference_claim_ids=references,
            legal_form_check="UNKNOWN", cross_section_check="UNKNOWN", text_check="UNKNOWN",
            unity_check="UNKNOWN",
        ))
        features.append({
            "id": feature_id, "claim_id": claim_id, "type": "COMPOSITION",
            "text": "Предложение о фармацевтической композиции раскрыто в проектном задании; рецептура и экспериментальные данные о композиции отсутствуют.",
            "evidence_ids": brief_ids, "assertion_ids": [],
            "disclosure_check": "PASS", "semantic_check": "UNKNOWN", "scope_review": "UNKNOWN",
        })
        claim_texts.append({
            "id": claim_id, "number": next_number, "type": "COMPOSITION", "markush_id": None,
            "text": text, "status_hint": "REVIEW", "formula_number": None,
            "covered_compound_ids": [], "proposal_only": True,
        })
        next_number += 1

    disclosed_use = "онколог" in brief_text and "репарац" in brief_text
    if references and disclosed_use:
        claim_id = f"CL{next_number:02d}"
        feature_id = f"F{next_number:02d}"
        text = f"{next_number}. Применение соединения по {reference_phrase} для получения лекарственного средства, предназначенного для лечения онкологического заболевания, ассоциированного с нарушением репарации ДНК."
        claims.append(_claim_base(
            claim_id, next_number, "THERAPEUTIC_USE", text, feature_id,
            external_evidence=brief_ids, reference_claim_ids=references,
            legal_form_check="UNKNOWN", cross_section_check="UNKNOWN", text_check="UNKNOWN",
            unity_check="UNKNOWN",
        ))
        features.append({
            "id": feature_id, "claim_id": claim_id, "type": "THERAPEUTIC_PROPOSAL",
            "text": "Предлагаемое медицинское применение раскрыто как направление проекта; клиническая эффективность и терапевтическая безопасность представленными опытами не установлены.",
            "evidence_ids": brief_ids, "assertion_ids": [],
            "disclosure_check": "PASS", "semantic_check": "UNKNOWN", "scope_review": "UNKNOWN",
            "medical_disclosure_evidence_ids": brief_ids, "medical_disclosure_check": "PASS", "reviewer": None,
        })
        claim_texts.append({
            "id": claim_id, "number": next_number, "type": "THERAPEUTIC_USE", "markush_id": None,
            "text": text, "status_hint": "REVIEW", "formula_number": None,
            "covered_compound_ids": [], "proposal_only": True,
        })
        next_number += 1

    package = {
        "version": "0.2.0",
        "project_id": str(bundle.get("project_id") or data.get("project_id") or "USP1"),
        "jurisdiction": "RU",
        "models": sidecar_models,
        "claims": claims,
        "claim_features": features,
        "scope_extensions": [],
        "language": "ru",
    }
    return {
        "status": "GENERATED" if claims else "NO_VALIDATED_MARKUSH_CANDIDATES",
        "package": package,
        "candidate_texts": claim_texts,
        "variable_descriptions": {model.get("id"): variable_definitions(model, "ru") for model in models},
        "standalone_compounds": [item.get("id") for item in standalone_compounds],
        "notes": [
            "Generated claims are drafting candidates, not a filing-ready claim set.",
            "Only exact observed combinations from each CSPE model are used; no independent Cartesian expansion is authorised.",
            "Structures outside all narrow Markush models are drafted as separate individual-structure candidates and are not added to a Markush family.",
            "Composition and therapeutic-use claims are proposal-only and remain subject to disclosure, formulation, unity and legal-form review.",
            "Selecting a Markush candidate does not approve it; only an explicit approval action changes the source record to APPROVED.",
        ],
    }


def validate_claim_package(bundle: dict, generated: dict, draft: dict, attestations: list[dict] | None = None,
                           trusted_reviewers: list[str] | None = None) -> dict:
    package = generated.get("package")
    if not package:
        return {"status": generated.get("status", "NOT_GENERATED"), "initial": {"errors": [generated.get("message", "No package")], "decisions": []}, "regulatory": None, "attestation_template": []}
    base = bundle.get("scientific_data", {})
    initial = run_claim_schema_validation(base, package)
    document = {
        "abstract": str(draft.get("abstract") or ""),
        "application_title": str(draft.get("application_title") or ""),
        "technical_field": str(draft.get("technical_field") or ""),
        "summary": str(draft.get("summary") or ""),
        "jurisdiction": "RU",
    }
    if initial.get("errors"):
        return {"status": "BLOCKED", "initial": initial, "regulatory": None, "attestation_template": [], "document_snapshot": document}

    trusted = list(trusted_reviewers or [])
    attestation_rows = list(attestations or [])
    regulatory = evaluate(base, package, document, attestation_rows, trusted)
    snapshot = digest(base, package, document)
    rules_path = Path(__file__).resolve().parent / "schemas" / "regulatory_rules_ru.json"
    rules = json.loads(rules_path.read_text(encoding="utf-8"))["rules"]
    template = []
    document_rules = [rule for rule in rules if rule.get("method") == "ATTESTATION" and rule.get("scope") == "DOCUMENT"]
    for rule in document_rules:
        template.append({
            "target_id": "DOCUMENT", "rule_id": rule["id"], "status": "UNKNOWN",
            "reviewer": None, "rationale": "", "snapshot_sha256": snapshot, "evidence_ids": [],
        })
    independent_count = sum(not claim.get("parent_ids") for claim in package.get("claims", []))
    for claim in package.get("claims", []):
        applicable = {"ALL", claim["type"], "RANGE_OR_KNOWN_FORM"}
        if claim["type"].startswith("COMPOUND_"):
            applicable.add("BIOACTIVE_COMPOUND")
        if independent_count > 1 and not claim.get("parent_ids"):
            applicable.add("MULTI_INDEPENDENT")
        for rule in rules:
            if rule.get("method") != "ATTESTATION" or rule.get("scope") != "CLAIM":
                continue
            if applicable.intersection(rule.get("targets") or []):
                template.append({
                    "target_id": claim["id"], "rule_id": rule["id"], "status": "UNKNOWN",
                    "reviewer": None, "rationale": "", "snapshot_sha256": snapshot, "evidence_ids": [],
                })

    decisions = [item.get("decision") for item in regulatory.get("claims", [])]
    if initial.get("errors") or any(item == "BLOCK" for item in decisions):
        status = "BLOCKED"
    elif not regulatory.get("export_ready") or any(item == "REVIEW" for item in decisions):
        status = "REVIEW_REQUIRED"
    else:
        status = "READY_FOR_FINAL_HUMAN_REVIEW"
    return {
        "status": status,
        "initial": initial,
        "regulatory": regulatory,
        "snapshot_sha256": snapshot,
        "attestation_template": template,
        "document_snapshot": document,
        "trusted_reviewer_count": len(trusted),
        "attestations_supplied": len(attestation_rows),
        "disclaimer": "This is an internal evidence and release gate, not legal certification or a patentability opinion.",
    }


def claim_text_for_docx(generated: dict, validation: dict) -> list[dict]:
    decisions = {}
    regulatory = validation.get("regulatory") or {}
    for item in regulatory.get("claims", []) or []:
        decisions[item.get("claim_id")] = item.get("decision")
    initial = validation.get("initial") or {}
    for item in initial.get("decisions", []) or []:
        decisions[item.get("claim_id")] = item.get("decision")
    out = []
    for claim in generated.get("candidate_texts") or []:
        row = dict(claim)
        row["validation_decision"] = decisions.get(row.get("id"), "REVIEW")
        out.append(row)
    return out
