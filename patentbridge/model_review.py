"""Evidence-linked LLM review of a deterministic patent draft.

Suggestions are advisory and never replace source records, chemical graphs,
claims, or the public application text automatically.
"""

from __future__ import annotations

import json
import re


SECTIONS = {"technical_field", "background", "summary", "technical_problem", "technical_result", "detailed_description", "examples"}


def review_draft(bundle: dict, draft: dict, gap_report: dict, provider) -> dict:
    if getattr(provider, "name", "none") == "none":
        return {"status": "SKIPPED_NO_MODEL", "issues": [], "rejected": []}
    evidence = []
    for row in bundle.get("scientific_data", {}).get("evidence", []):
        if row.get("id") == "E-PROJECT-BRIEF" or row.get("source_id") in {"BIO", "HERG_METHOD", "PK_METHOD", "LCMS_METHOD"}:
            evidence.append({
                "id": row.get("id"),
                "source": row.get("source_id"),
                "text": str(row.get("original_text") or "")[:900],
            })
    evidence = evidence[:12]
    gaps = [
        {"id": row.get("id"), "severity": row.get("severity"), "detail": str(row.get("detail") or "")[:300],
         "recommendation": str(row.get("recommendation") or "")[:300], "evidence_ids": row.get("evidence_ids") or []}
        for row in (gap_report.get("findings") or [])[:30]
    ]
    valid_ids = {row["id"] for row in evidence + gaps if row.get("id")}
    context = {
        "draft": {key: str(draft.get(key) or "")[:1800] for key in SECTIONS},
        "evidence": evidence,
        "detected_gaps": gaps,
        "measurement_counts": {
            assay: sum(1 for row in bundle.get("scientific_data", {}).get("results", [])
                       if row.get("assay_id") == assay and row.get("availability") == "PRESENT" and row.get("value") is not None)
            for assay in ("usp1_enzymatic", "cell_proliferation", "herg")
        },
        "source_scope": "Quoted patent methods describe prior art; project assay methods describe this dataset. They need not be identical.",
    }
    system = (
        "Объясни для редактора только конкретные пробелы, уже отмеченные детерминированным детектором. "
        "Верни строго JSON вида {\"issues\":[{\"section\":\"summary\",\"concern\":\"...\","
        "\"suggested_wording\":\"...\",\"evidence_ids\":[\"E-...\"]}]}. "
        "До пяти замечаний. У каждого замечания укажи существующий GAP-ID и при необходимости ID источника. "
        "Не придумывай опыты, числа, результаты, новизну или лечебную эффективность. "
        "Не считай различие между методикой цитируемого патента и методикой проекта противоречием. "
        "Не называй число неподтверждённым из-за отсутствия его в короткой выдержке: сводные количества даны отдельно. "
        "Не предлагай текст пунктов формулы. Если подходящих пробелов нет, верни пустой список."
    )
    answer = provider.complete(system, json.dumps(context, ensure_ascii=False))
    if not answer:
        return {"status": "MODEL_CALL_FAILED", "issues": [], "rejected": ["empty_response"]}
    raw = answer.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE)
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {"status": "INVALID_MODEL_JSON", "issues": [], "rejected": ["invalid_json"]}
    if not isinstance(parsed, dict) or not isinstance(parsed.get("issues"), list):
        return {"status": "INVALID_MODEL_SCHEMA", "issues": [], "rejected": ["issues_not_list"]}
    accepted = []
    rejected = []
    for index, row in enumerate(parsed["issues"][:5], start=1):
        if not isinstance(row, dict):
            rejected.append(f"issue_{index}:not_object")
            continue
        section = str(row.get("section") or "")
        concern = str(row.get("concern") or "").strip()
        wording = str(row.get("suggested_wording") or "").strip()
        ids = row.get("evidence_ids")
        if section not in SECTIONS or not concern or not wording or not isinstance(ids, list) or not ids or any(item not in valid_ids for item in ids) or not any(str(item).startswith("GAP-") for item in ids):
            rejected.append(f"issue_{index}:invalid_reference_or_field")
            continue
        if len(concern) > 500 or len(wording) > 1000 or re.search(r"\bISM\d+\b", wording, flags=re.IGNORECASE):
            rejected.append(f"issue_{index}:unsafe_or_oversized_text")
            continue
        accepted.append({"section": section, "concern": concern, "suggested_wording": wording, "evidence_ids": ids})
    return {
        "status": "REVIEW_REQUIRED" if accepted else "NO_ACCEPTED_SUGGESTIONS",
        "issues": accepted,
        "rejected": rejected,
        "input_evidence_ids": sorted(valid_ids),
        "applied_to_application": False,
    }
