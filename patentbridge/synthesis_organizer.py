"""Lossless synthesis-method de-duplication for patent drafting.

Only identical stage bodies after resolving explicit local predecessor references
and normalising the heading number/whitespace are consolidated. Near matches are never merged; source text
is preserved verbatim in the returned records.
"""

from __future__ import annotations

import re
from collections import defaultdict

_STAGE = re.compile(r"(?m)^Стадия\s+(\d+)\.")


def _normalise_stage(text: str) -> str:
    value = re.sub(r"^Стадия\s+\d+\.", "Стадия #.", text.strip(), count=1)
    return "\n".join(line.rstrip() for line in value.splitlines()).strip()


def _split_procedure(text: str) -> tuple[str, list[dict]]:
    matches = list(_STAGE.finditer(text or ""))
    if not matches:
        return (text or "").strip(), []
    preamble = (text or "")[:matches[0].start()].strip()
    stages = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        block = text[match.start():end].strip()
        stages.append({"stage_number": int(match.group(1)), "text": block, "signature": _normalise_stage(block)})
    titles = {}
    for stage in stages:
        original = stage["text"]
        def resolve(match):
            title = titles.get(int(match.group(1)))
            return "(промежуточное соединение: " + title + ")" if title else match.group(0)
        resolved = re.sub(r"\(продукт стадии (\d+)\)", resolve, original)
        stage["resolved_text"] = resolved
        stage["signature"] = _normalise_stage(resolved)
        # Keep references with unresolved predecessors scoped to their original procedure.
        if re.search(r"\(продукт стадии \d+\)", resolved):
            stage["signature"] += "\n" + text
        title = re.sub(r"^Стадия\s+\d+\.\s*Получение\s+", "", original.splitlines()[0])
        titles[stage["stage_number"]] = title
    return preamble, stages


def organise_syntheses(syntheses: list[dict]) -> dict:
    """Return common exact stages and per-compound references without mutating input."""

    parsed: dict[str, dict] = {}
    occurrences: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
    first_seen: list[str] = []
    for synthesis in syntheses or []:
        cid = str(synthesis.get("compound_id") or "")
        preamble, stages = _split_procedure(str(synthesis.get("procedure") or ""))
        parsed[cid] = {"synthesis_id": synthesis.get("id"), "preamble": preamble, "stages": stages, "whole_procedure": str(synthesis.get("procedure") or "")}
        for stage in stages:
            signature = stage["signature"]
            if signature not in occurrences:
                first_seen.append(signature)
            occurrences[signature].append((cid, stage["stage_number"], stage["resolved_text"]))

    shared = [signature for signature in first_seen if len({x[0] for x in occurrences[signature]}) >= 2]
    shared.sort(key=lambda signature: (-len({x[0] for x in occurrences[signature]}), first_seen.index(signature)))
    method_id_by_signature = {signature: f"G{index:02d}" for index, signature in enumerate(shared, start=1)}

    common_methods = []
    for signature in shared:
        rows = occurrences[signature]
        text = rows[0][2]
        common_methods.append({
            "id": method_id_by_signature[signature],
            "text": re.sub(r"^Стадия\s+\d+\.\s*", "", text, count=1),
            "source_text": text,
            "compound_ids": sorted({row[0] for row in rows}),
            "source_stage_numbers": sorted({row[1] for row in rows}),
            "occurrences": len(rows),
            "signature": signature,
            "consolidation": "EXACT_STAGE_MATCH",
        })

    per_compound = {}
    total_stages = 0
    replaced_stages = 0
    for cid, record in parsed.items():
        stage_rows = []
        for stage in record["stages"]:
            total_stages += 1
            method_id = method_id_by_signature.get(stage["signature"])
            if method_id:
                replaced_stages += 1
                stage_rows.append({"stage_number": stage["stage_number"], "heading": stage["text"].splitlines()[0].strip(), "method_id": method_id, "text": None, "source_text": stage["text"]})
            else:
                stage_rows.append({"stage_number": stage["stage_number"], "heading": stage["text"].splitlines()[0].strip(), "method_id": None, "text": stage["text"]})
        per_compound[cid] = {
            "synthesis_id": record["synthesis_id"],
            "preamble": record["preamble"],
            "stages": stage_rows,
            "whole_procedure": record["whole_procedure"] if not record["stages"] else None,
        }

    return {
        "method": "exact-stage-deduplication",
        "common_methods": common_methods,
        "per_compound": per_compound,
        "statistics": {
            "synthesis_records": len(parsed),
            "stage_occurrences": total_stages,
            "shared_stage_occurrences": replaced_stages,
            "unique_shared_methods": len(common_methods),
            "deduplicated_occurrences": max(0, replaced_stages - len(common_methods)),
        },
        "limitations": [
            "Only exact stage text, after whitespace and local stage-number normalisation, is consolidated.",
            "Similar but non-identical procedures remain separate.",
            "No reagent, amount, temperature, time, yield or work-up detail is inferred or changed.",
        ],
    }
