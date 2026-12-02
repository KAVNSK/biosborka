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
        f"Описано {_compound_phrase(count)}, для которых в исходных файлах есть химические структуры. "
        "Биологическая активность приведена только там, где в таблице есть измеренный IC50."
    )
    description = _slot_lines(slots, "ru")
    if narrow["models"]:
        for model in narrow["models"]:
            description.append(_model_sentence(model, "ru", bundle))
    else:
        description.append("Валидная узкая формула Маркуша для этого прогона не получена.")
    for item in slots:
        if item["slot"] != "conservative":
            description.append(f"Слот {item['slot']}: {item['status']}.")
    examples = []
    by_compound = {item["compound_id"]: item for item in data["syntheses"]}
    for compound in data["compounds"]:
        lines = [f"{_compound_heading(compound, 'ru')} Структура подтверждена SDF."]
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
    claims = _claims_text(bundle, "ru")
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
            description.append(_model_sentence(model, "en", bundle))
    else:
        description.append("No valid narrow Markush was produced for this run.")
    for item in slots:
        if item["slot"] != "conservative":
            description.append(f"Slot {item['slot']}: {item['status']}.")
    examples = []
    by_compound = {item["compound_id"]: item for item in data["syntheses"]}
    for compound in data["compounds"]:
        lines = [f"{_compound_heading(compound, 'en')} The structure is taken from the SDF."]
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
        "claims": _claims_text(bundle, "en"),
        "scientific_review": russian["scientific_review"],
    }


def _slot_lines(slots: list[dict], language: str) -> list[str]:
    balanced = next((item for item in slots if item["slot"] == "balanced"), {})
    if language == "en":
        lines = ["The narrow formula uses observed graphs only. Broader formulas stay drafts and do not open the claims."]
        if balanced.get("breadth_gain") == 0:
            lines.append("The product of observed substituents added no new structures.")
        lines.extend(_refusal_lines(balanced.get("refusals") or [], "en"))
        return lines
    lines = ["Узкая формула собрана только из наблюдаемых графов. Более широкие варианты остаются черновиком и не открывают формулу изобретения."]
    if balanced.get("breadth_gain") == 0:
        lines.append("Произведение наблюдаемых заместителей не добавило новых структур.")
    lines.extend(_refusal_lines(balanced.get("refusals") or [], "ru"))
    return lines


def patent_and_lab(compound: dict) -> tuple[str, str]:
    lab = str(compound["original_ids"][0])
    patent = str(compound["original_ids"][1]) if len(compound["original_ids"]) > 1 else lab
    return patent, lab


def _compound_heading(compound: dict, language: str) -> str:
    patent, lab = patent_and_lab(compound)
    if language == "en":
        if patent == lab:
            return f"Compound {patent}."
        return f"Compound {patent} (laboratory number {lab})."
    if patent == lab:
        return f"Соединение {patent}."
    return f"Соединение {patent} (лабораторный номер {lab})."


def _covered_labels(model: dict, bundle: dict, language: str) -> str:
    by_id = {item["id"]: item for item in bundle["scientific_data"]["compounds"]}
    labels = []
    for compound_id in model.get("covered_compound_ids") or []:
        compound = by_id.get(compound_id)
        if compound is None:
            labels.append(compound_id)
            continue
        patent, lab = patent_and_lab(compound)
        if patent == lab:
            labels.append(patent)
        elif language == "en":
            labels.append(f"{patent} (laboratory number {lab})")
        else:
            labels.append(f"{patent} (лабораторный номер {lab})")
    return ", ".join(labels)


def _model_sentence(model: dict, language: str, bundle: dict) -> str:
    ids = _covered_labels(model, bundle, language)
    if language == "en":
        sentence = f"{model['id']}: {model['strategy']}; compounds {ids}."
        label = "observed substituents"
    else:
        sentence = f"{model['id']}: {model['strategy']}; соединения {ids}."
        label = "наблюдаемые заместители"
    variants = list((model.get("r_variants") or {}).values())
    if variants:
        sentence = sentence[:-1] + f"; {label}: {', '.join(variants)}."
    return sentence


def _compound_phrase(count: int) -> str:
    n = abs(count) % 100
    last = n % 10
    if 11 <= n <= 14 or last == 0 or last >= 5:
        word = "соединений"
    elif last == 1:
        word = "соединение"
    else:
        word = "соединения"
    return f"{count} {word}"


def _refusal_lines(refusals: list[dict], language: str) -> list[str]:
    kinds = {item.get("status") for item in refusals}
    if language == "en":
        text = {
            "core_too_small": "A cluster without a narrow formula was refused because the common core is too small to draw one skeleton for every member.",
            "singleton": "Single structures were not turned into a Markush formula.",
            "no_valid_markush": "A cluster without a narrow formula was refused because no shared decomposition rebuilds every member.",
        }
    else:
        text = {
            "core_too_small": "Кластер без узкой формулы отклонён: общее ядро слишком мало, чтобы обвести один скелет на все его структуры.",
            "singleton": "Одиночные структуры не собраны в формулу Маркуша.",
            "no_valid_markush": "Кластер без узкой формулы отклонён: общее разложение не восстанавливает все структуры.",
        }
    return [text[kind] for kind in ("core_too_small", "singleton", "no_valid_markush") if kind in kinds]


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


def _claims_text(bundle: dict, language: str) -> str:
    handoff = bundle.get("markush_handoff")
    if not bundle.get("selected_markush_id") or not handoff:
        if language == "en":
            return "Claims are not drafted: no Markush model has been approved by a person."
        return "Раздел Claims не сформирован: формула Маркуша не отмечена как выбранная человеком."
    labels = _covered_labels(
        {"covered_compound_ids": handoff.get("covered_compound_ids") or []},
        bundle,
        language,
    )
    groups = []
    for key, values in (handoff.get("variables") or {}).items():
        groups.append(f"{key}: {', '.join(values)}")
    extra = ""
    if groups:
        if language == "en":
            extra = " Observed groups: " + "; ".join(groups) + "."
        else:
            extra = " Наблюдаемые группы: " + "; ".join(groups) + "."
    if language == "en":
        return (
            f"The selected formula is {handoff['markush_id']}. "
            f"It covers compounds {labels}."
            f"{extra} "
            "The claim does not add structures beyond those rebuilt from this formula."
        )
    return (
        f"Выбранная формула — {handoff['markush_id']}. "
        f"Она покрывает соединения {labels}."
        f"{extra} "
        "Пункт не добавляет структуры сверх тех, которые эта формула собирает обратно."
    )


def _review(bundle: dict) -> str:
    lines = ["Проверка перед текстом:"]
    for item in bundle.get("validation_feedback") or []:
        lines.append(item.get("description") or "")
    if bundle.get("unresolved_relationships"):
        lines.append("Неразрешённые связи не включены в примеры как подтверждённые факты.")
    lines.append(_hypothesis_line(bundle))
    return "\n".join(lines)


def _hypothesis_line(bundle: dict) -> str:
    paired = []
    by_compound: dict[str, dict[str, float]] = {}
    for row in bundle["scientific_data"].get("results") or []:
        if row.get("availability") != "PRESENT" or row.get("value") is None:
            continue
        by_compound.setdefault(row["compound_id"], {})[row["assay_id"]] = float(row["value"])
    for values in by_compound.values():
        if "usp1_enzymatic" in values and "cell_proliferation" in values:
            paired.append((values["usp1_enzymatic"], values["cell_proliferation"]))
    if len(paired) < 3:
        return "Гипотеза не проверялась: парных измерений ферментного и клеточного IC50 слишком мало."
    agree = 0
    disagree = 0
    for left in range(len(paired)):
        for right in range(left + 1, len(paired)):
            enzyme = paired[left][0] - paired[right][0]
            cell = paired[left][1] - paired[right][1]
            if enzyme == 0 or cell == 0:
                continue
            if enzyme * cell > 0:
                agree += 1
            else:
                disagree += 1
    if agree > disagree:
        return (
            "Гипотеза, не экспериментальный факт: где измерены оба IC50, "
            "меньший ферментный IC50 чаще совпадает с меньшим клеточным IC50."
        )
    return "Гипотеза не подтвердилась на имеющихся парах: меньший ферментный IC50 не чаще совпадает с меньшим клеточным."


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
    answer = provider.complete(system, json.dumps({key: draft[key] for key in _POLISH_KEYS}, ensure_ascii=False))
    if not answer:
        return None
    try:
        parsed = json.loads(answer)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict) or any(key not in parsed for key in _POLISH_KEYS):
        return None
    candidate = {
        "language": draft["language"],
        "scientific_review": draft["scientific_review"],
        "technical_field": draft["technical_field"],
        "background": draft["background"],
        **{key: str(parsed[key]) for key in _POLISH_KEYS},
    }
    if not _same_numbers(draft, candidate):
        return None
    return candidate


_SECTIONS = ("technical_field", "background", "summary", "detailed_description", "examples", "claims")
_POLISH_KEYS = ("summary", "detailed_description", "examples", "claims")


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
