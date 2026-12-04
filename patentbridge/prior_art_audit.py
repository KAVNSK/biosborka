"""Local prior-art reference audit and reproducible search-plan generation.

This is not a live patent-database search and never outputs a novelty opinion.
"""

from __future__ import annotations

import re


def audit_prior_art(cards: list[dict], bundle: dict, claims_package: dict | None = None) -> dict:
    records = []
    seen = set()
    missing = []
    for index, card in enumerate(cards or [], start=1):
        required = ("patent_id", "locator", "quote", "topic")
        absent = [key for key in required if not str(card.get(key) or "").strip()]
        if absent:
            missing.append({"index": index, "missing_fields": absent})
            continue
        key = (card["patent_id"].strip(), card["locator"].strip())
        if key in seen:
            missing.append({"index": index, "duplicate_of": key})
            continue
        seen.add(key)
        topic = str(card["topic"]).lower()
        if "usp1" in topic or "uaf1" in topic:
            relevance = "TARGET_OR_COMPOUND_CONTEXT"
        elif "assay" in topic or "enzymatic" in topic or "cell" in topic:
            relevance = "METHOD_CONTEXT"
        else:
            relevance = "UNCLASSIFIED_LOCAL_REFERENCE"
        records.append({
            "patent_id": str(card["patent_id"]),
            "locator": str(card["locator"]),
            "topic": str(card["topic"]),
            "relevance": relevance,
            "quote_available": bool(str(card.get("quote") or "").strip()),
        })

    compounds = bundle.get("scientific_data", {}).get("compounds", [])
    target = "USP1"
    title = "USP1 inhibitors, pharmaceutical compositions and methods of use"
    search_queries = [
        '"USP1 inhibitor" patent small molecule',
        '"USP1/UAF1" inhibitor compound patent',
        'USP1 inhibitor pyrazolopyridine patent',
        'USP1 inhibitor heteroaryl pharmaceutical composition patent',
    ]
    if claims_package and claims_package.get("claims"):
        search_queries.append('USP1 inhibitor claims Markush heteroaryl substituent')

    return {
        "version": "2.2.0",
        "status": "LOCAL_CARDS_AUDITED_SEARCH_NOT_EXECUTED" if records else "NO_LOCAL_CARDS_SEARCH_NOT_EXECUTED",
        "jurisdiction_profile": "RU",
        "target": target,
        "application_title": title,
        "compound_structures_available": len(compounds),
        "local_reference_count": len(records),
        "local_references": records,
        "input_issues": missing,
        "search_plan": {
            "queries": search_queries,
            "suggested_databases": ["Роспатент", "WIPO PATENTSCOPE", "Espacenet", "Google Patents"],
            "execution_status": "NOT_EXECUTED",
        },
        "novelty_and_inventive_step": "NOT_ASSESSED",
        "structure_to_prior_art_comparison": "NOT_PERFORMED: local cards do not provide a complete machine-readable set of prior-art structures.",
        "limitations": [
            "Only supplied local prior-art cards were audited.",
            "No external patent database was queried.",
            "A matching target, assay or topic is not a structural disclosure match.",
            "This report must not be used as a novelty, inventive-step or freedom-to-operate opinion.",
        ],
    }
