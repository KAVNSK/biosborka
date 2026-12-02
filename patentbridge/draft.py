"""Write the four sections from the bundle. Every number in the draft comes from the bundle."""

from __future__ import annotations

import json
import re


def write_draft(bundle: dict, language: str, markush_slots: list[dict], provider=None, cards=None) -> dict:
    if language == "en":
        draft = _english(bundle, markush_slots)
    else:
        draft = _russian(bundle, markush_slots)
    draft["technical_field"] = technical_field(bundle, language)
    draft["background"] = background(cards or [], provider, language)
    used_model = False
    if provider is not None:
        polished = _polish(draft, provider, language)
        if polished and _same_numbers(draft, polished):
            draft = polished
            used_model = True
    draft["claims_status"] = "BLOCKED" if bundle.get("selected_markush_id") is None else "DRAFT"
    draft["polished"] = used_model
    return draft


def numbers_outside_bundle(text: str, bundle: dict, extra_texts: list[str] | None = None) -> list[str]:
    """A number is allowed when it already appears in the bundle evidence, results, or compound ids."""

    allowed = set()
    data = bundle["scientific_data"]
    for result in data["results"]:
        if result["value"] is not None:
            allowed.add(_norm(result["value"]))
    for compound in data["compounds"]:
        for original in compound["original_ids"]:
            allowed.add(_norm(original))
    for evidence in data["evidence"]:
        for match in re.findall(r"\d+(?:[.,]\d+)?", evidence.get("original_text") or ""):
            allowed.add(_norm(match))
    for synthesis in data["syntheses"]:
        for match in re.findall(r"\d+(?:[.,]\d+)?", synthesis.get("procedure") or ""):
            allowed.add(_norm(match))
    for extra in extra_texts or []:
        for match in re.findall(r"\d+(?:[.,]\d+)?", extra or ""):
            allowed.add(_norm(match))
    unknown = []
    for match in re.findall(r"\d+(?:[.,]\d+)?", text):
        if _norm(match) not in allowed:
            unknown.append(match)
    return unknown


def _russian(bundle: dict, slots: list[dict]) -> dict:
    data = bundle["scientific_data"]
    count = len(data["compounds"])
    narrow = next(item for item in slots if item["slot"] == "conservative")
    summary = (
        f"Описаны {count} соединения, для которых в исходных файлах есть химические структуры. "
        "Биологическая активность приведена только там, где в таблице есть измеренный IC50."
    )
    description = _slot_lines(slots, "ru")
    if narrow["models"]:
        for model in narrow["models"]:
            description.append(
                f"{model['id']}: {model['strategy']}; соединения {', '.join(model['covered_compound_ids'])}."
            )
    else:
        description.append("Валидная узкая формула Маркуша для этого прогона не получена.")
    for item in slots:
        if item["slot"] != "conservative":
            description.append(f"Слот {item['slot']}: {item['status']}.")
    examples = []
    by_compound = {item["compound_id"]: item for item in data["syntheses"]}
    for compound in data["compounds"]:
        number = compound["original_ids"][0]
        lines = [f"Соединение {number}. Структура подтверждена SDF."]
        synthesis = by_compound.get(compound["id"])
        if synthesis:
            lines.append(synthesis["procedure"][:1200])
        for result in data["results"]:
            if result["compound_id"] != compound["id"]:
                continue
            if result["availability"] != "PRESENT":
                lines.append(f"{result['assay_id']}: измерение не проводилось.")
            else:
                lines.append(
                    f"{result['assay_id']}: IC50 {result['value']} {result['unit']}, категория {result['category']}."
                )
        examples.append(" ".join(lines))
    claims = (
        "Раздел Claims не сформирован: формула Маркуша не отмечена как выбранная человеком."
    )
    review = _review(bundle)
    return {
        "language": "ru",
        "summary": summary,
        "detailed_description": "\n".join(description),
        "examples": "\n\n".join(examples),
        "claims": claims,
        "scientific_review": review,
    }


def _english(bundle: dict, slots: list[dict]) -> dict:
    russian = _russian(bundle, slots)
    data = bundle["scientific_data"]
    count = len(data["compounds"])
    narrow = next(item for item in slots if item["slot"] == "conservative")
    summary = (
        f"The source files describe {count} compounds with chemical structures. "
        "Biological activity is stated only where a measured IC50 is present in the table."
    )
    description = _slot_lines(slots, "en")
    if narrow["models"]:
        for model in narrow["models"]:
            description.append(
                f"{model['id']}: {model['strategy']}; compounds {', '.join(model['covered_compound_ids'])}."
            )
    else:
        description.append("No valid narrow Markush was produced for this run.")
    for item in slots:
        if item["slot"] != "conservative":
            description.append(f"Slot {item['slot']}: {item['status']}.")
    examples = []
    by_compound = {item["compound_id"]: item for item in data["syntheses"]}
    for compound in data["compounds"]:
        number = compound["original_ids"][0]
        lines = [f"Compound {number}. The structure is taken from the SDF."]
        synthesis = by_compound.get(compound["id"])
        if synthesis:
            lines.append(synthesis["procedure"][:1200])
        for result in data["results"]:
            if result["compound_id"] != compound["id"]:
                continue
            if result["availability"] != "PRESENT":
                lines.append(f"{result['assay_id']}: not measured.")
            else:
                lines.append(
                    f"{result['assay_id']}: IC50 {result['value']} {result['unit']}, category {result['category']}."
                )
        examples.append(" ".join(lines))
    return {
        "language": "en",
        "summary": summary,
        "detailed_description": "\n".join(description),
        "examples": "\n\n".join(examples),
        "claims": "Claims are not drafted: no Markush model has been approved by a person.",
        "scientific_review": russian["scientific_review"],
    }


def _slot_lines(slots: list[dict], language: str) -> list[str]:
    balanced = next((item for item in slots if item["slot"] == "balanced"), {})
    if language == "en":
        lines = ["The narrow formula uses observed graphs only. Broader formulas stay drafts and do not open the claims."]
        if balanced.get("breadth_gain") == 0:
            lines.append("The product of observed substituents added no new structures.")
        if balanced.get("refusals"):
            lines.append("A cluster without a narrow formula was refused because the common core is too small.")
        return lines
    lines = ["Узкая формула собрана только из наблюдаемых графов. Более широкие варианты остаются черновиком и не открывают формулу изобретения."]
    if balanced.get("breadth_gain") == 0:
        lines.append("Произведение наблюдаемых заместителей не добавило новых структур.")
    if balanced.get("refusals"):
        lines.append("Кластер без узкой формулы отклонён: общее ядро слишком мало.")
    return lines


def technical_field(bundle: dict, language: str) -> str:
    targets = [item["target"] for item in bundle["scientific_data"].get("assays") or [] if item.get("target")]
    joined = ", ".join(targets)
    if language == "en":
        if not joined:
            return "The invention relates to the compounds in the source files. The recorded endpoint is IC50."
        return f"The invention relates to compounds assayed against {joined}. The recorded endpoint is IC50."
    if not joined:
        return "Изобретение относится к соединениям из исходных файлов. Записанная конечная точка — IC50."
    return f"Изобретение относится к соединениям, испытанным на {joined}. Записанная конечная точка — IC50."


def background(cards: list[dict], provider, language: str) -> str:
    if not cards:
        if language == "en":
            return "Prior-art cards have not been collected."
        return "Предшествующий уровень техники по карточкам не собран."
    blocks = [f"{card['patent_id']}, {card['locator']}: {card['quote']}" for card in cards]
    text = "\n".join(blocks)
    if provider is None:
        return text
    system = (
        "Перескажи только переданные цитаты предшествующего уровня. "
        "Не добавляй числа, патенты и номера соединений."
    )
    answer = provider.complete(system, text)
    if not answer or not _closed_numbers(answer, text) or _adds_our_compound(answer, text):
        return text
    return answer.strip()


def _closed_numbers(answer: str, source: str) -> bool:
    allowed = {_norm(item) for item in re.findall(r"\d+(?:[.,]\d+)?", source)}
    for number in re.findall(r"\d+(?:[.,]\d+)?", answer):
        if _norm(number) not in allowed:
            return False
    return True


def _adds_our_compound(answer: str, source: str) -> bool:
    pattern = re.compile(r"(?i)(соединени\w*|compound)\s+\d+")
    return bool(pattern.search(answer)) and not bool(pattern.search(source))


def _review(bundle: dict) -> str:
    lines = ["Проверка перед текстом:"]
    for item in bundle.get("validation_feedback") or []:
        lines.append(item.get("description") or "")
    if bundle.get("unresolved_relationships"):
        lines.append("Неразрешённые связи не включены в примеры как подтверждённые факты.")
    return "\n".join(lines)


def _polish(draft: dict, provider, language: str) -> dict | None:
    if provider is None:
        return None
    system = (
        "Верни только JSON с ключами summary, detailed_description, examples, claims. "
        "Сохрани все числа без изменений и не добавляй новых. "
        "Если claims сообщает, что формула не написана, не пиши пункты формулы."
    )
    if language == "en":
        system += " Пиши по-английски."
    answer = provider.complete(system, json.dumps({key: draft[key] for key in _SECTIONS}, ensure_ascii=False))
    if not answer:
        return None
    try:
        parsed = json.loads(answer)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict) or any(key not in parsed for key in _SECTIONS):
        return None
    candidate = {
        "language": draft["language"],
        "scientific_review": draft["scientific_review"],
        **{key: str(parsed[key]) for key in _SECTIONS},
    }
    if not _same_numbers(draft, candidate):
        return None
    return candidate


_SECTIONS = ("technical_field", "background", "summary", "detailed_description", "examples", "claims")


def _same_numbers(left: dict, right: dict) -> bool:
    return _number_set(_join(left)) == _number_set(_join(right))


def _join(draft: dict) -> str:
    return "\n".join(str(draft.get(key, "")) for key in _SECTIONS)


def _number_set(text: str) -> set[str]:
    return {_norm(item) for item in re.findall(r"\d+(?:[.,]\d+)?", text)}


def _norm(value) -> str:
    return str(value).replace(",", ".").rstrip("0").rstrip(".") if "." in str(value) or "," in str(value) else str(int(float(value))) if _is_int(value) else str(value)


def _is_int(value) -> bool:
    try:
        return float(value) == int(float(str(value).replace(",", ".")))
    except (TypeError, ValueError):
        return False
