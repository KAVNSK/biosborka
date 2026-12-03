"""Write the four sections from the bundle. Every number in the draft comes from the bundle."""

from __future__ import annotations

import json
import re


def write_draft(bundle: dict, language: str, markush_slots: list[dict], provider=None, cards=None, problem: str = "", result: str = "") -> dict:
    if language == "en":
        draft = _english(bundle, markush_slots, problem, result)
    else:
        draft = _russian(bundle, markush_slots, problem, result)
    draft["technical_problem"] = (problem or "").strip()
    draft["technical_result"] = (result or "").strip()
    draft["technical_field"] = technical_field(bundle, language)
    draft["background"] = background(cards or [], provider, language)
    if language == "en":
        source = _review(bundle, "ru")
        translated = _translate_review(source, provider) if provider is not None else None
        draft["scientific_review"] = translated or (
            "Laboratory remarks are stored in findings.json.\n" + _hypothesis_line(bundle, "en")
        )
    used_model = False
    if provider is not None:
        polished = _polish(draft, provider, language)
        if polished and _same_numbers(draft, polished):
            draft = polished
            used_model = True
    draft["claims_status"] = "BLOCKED" if bundle.get("selected_markush_id") is None else "DRAFT"
    draft["polished"] = used_model
    note = _breadth_lines(markush_slots, language)
    if note:
        draft["detailed_description"] = draft["detailed_description"].rstrip() + "\n" + "\n".join(note)
    return draft


def rewrite_formula_text(draft: dict, bundle: dict, slots: list[dict]) -> dict:
    """Replace the formula paragraph and the claim. Procedures already in the draft stay."""

    language = draft.get("language") or "ru"
    if language == "en":
        description = _slot_lines(slots, "en")
        description.extend(_aim_lines(language, draft.get("technical_problem", ""), draft.get("technical_result", ""), bundle))
        empty = "No valid narrow Markush was produced for this run."
    else:
        description = _slot_lines(slots, "ru")
        description.append("Задача изобретения и технический результат не заданы: отдельного источника для них нет.")
        empty = "Валидная узкая формула Маркуша для этого прогона не получена."
    narrow = next(item for item in slots if item["slot"] == "conservative")
    if narrow["models"]:
        for model in narrow["models"]:
            description.append(_model_sentence(model, language, bundle))
    else:
        description.append(empty)
    description.extend(_breadth_lines(slots, language))
    updated = dict(draft)
    updated["detailed_description"] = "\n".join(description)
    updated["claims"] = _claims_text(bundle, language)
    updated["claims_status"] = "BLOCKED" if bundle.get("selected_markush_id") is None else "DRAFT"
    return updated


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


def _russian(bundle: dict, slots: list[dict], problem: str = "", result: str = "") -> dict:
    data = bundle["scientific_data"]
    count = len(data["compounds"])
    narrow = next(item for item in slots if item["slot"] == "conservative")
    summary = (
        f"Описано {_compound_phrase(count)}, для которых в исходных файлах есть химические структуры. "
        "Биологическая активность приведена только там, где в таблице есть измеренный IC50."
    )
    description = _slot_lines(slots, "ru")
    description.extend(_aim_lines("ru", problem, result, bundle))
    if narrow["models"]:
        for model in narrow["models"]:
            description.append(_model_sentence(model, "ru", bundle))
    else:
        description.append("Валидная узкая формула Маркуша для этого прогона не получена.")
    examples = []
    by_compound = {item["compound_id"]: item for item in data["syntheses"]}
    for compound in data["compounds"]:
        lines = [f"{_compound_heading(compound, 'ru')} Структура подтверждена SDF."]
        synthesis = by_compound.get(compound["id"])
        if synthesis:
            lines.append(synthesis["procedure"])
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
    review = _review(bundle, "ru")
    return {
        "language": "ru",
        "summary": summary,
        "detailed_description": "\n".join(description),
        "examples": "\n\n".join(examples),
        "claims": claims,
        "scientific_review": review,
    }


def _english(bundle: dict, slots: list[dict], problem: str = "", result: str = "") -> dict:
    russian = _russian(bundle, slots, problem, result)
    data = bundle["scientific_data"]
    count = len(data["compounds"])
    narrow = next(item for item in slots if item["slot"] == "conservative")
    summary = (
        f"The source files describe {count} compounds with chemical structures. "
        "Biological activity is stated only where a measured IC50 is present in the table."
    )
    description = _slot_lines(slots, "en")
    description.extend(_aim_lines("en", problem, result, bundle))
    if narrow["models"]:
        for model in narrow["models"]:
            description.append(_model_sentence(model, "en", bundle))
    else:
        description.append("No valid narrow Markush was produced for this run.")
    examples = []
    by_compound = {item["compound_id"]: item for item in data["syntheses"]}
    for compound in data["compounds"]:
        lines = [f"{_compound_heading(compound, 'en')} The structure is taken from the SDF."]
        synthesis = by_compound.get(compound["id"])
        if synthesis:
            lines.append(synthesis["procedure"])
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
        "scientific_review": _review(bundle, "en"),
    }


def _breadth_lines(slots: list[dict], language: str) -> list[str]:
    broad = next((item for item in slots if item["slot"] == "broad"), {})
    structures = [
        item
        for model in broad.get("models") or []
        for item in model.get("hypothetical") or []
        if item.get("smiles")
    ]
    if broad.get("status") == "module_not_connected" or not broad:
        if language == "en":
            return ["No broad formula is built: the substituent-class file is empty."]
        return ["Широкая формула не построена: список классов заместителей пуст."]
    if not structures:
        if language == "en":
            return ["The broad formula was checked. The classes added no structures."]
        return ["Широкая формула проверена. Классы новых структур не добавили."]
    if language == "en":
        return [
            "The broad Markush formula is drawn in the Markush section. "
            "Its structures are not in the source files and have no IC50. "
            "They stay out of the claim."
        ]
    return [
        "Широкая формула Маркуша нарисована в разделе Markush. "
        "Её структур нет в исходных файлах, IC50 не измерялся. "
        "В пункт формулы они не входят."
    ]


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
    labels.sort(key=lambda label: int(re.match(r"\d+", label).group()) if re.match(r"\d+", label) else 0)
    return ", ".join(labels)


_FRAGMENT_NAMES = {
    "C([*:1])[*:2]": ("метиленовый мостик", "methylene linker"),
    "CC(C)n1cc([*:4])nc1[*:3]": ("N-изопропилимидазол", "N-isopropylimidazole"),
    "CCn1cc([*:4])nc1[*:3]": ("N-этилимидазол", "N-ethylimidazole"),
    "Cc1cc([*:4])nn1[*:3]": ("метилпиразол", "methylpyrazole"),
    "[H][*:1]": ("водород", "hydrogen"),
    "C[*:1]": ("метил", "methyl"),
    "CO[*:1]": ("метокси", "methoxy"),
    "Cl[*:1]": ("хлор", "chloro"),
    "F[*:1]": ("фтор", "fluoro"),
}


def _fragment_name(smiles: str, language: str) -> str:
    pair = _FRAGMENT_NAMES.get(smiles)
    if pair is None:
        return smiles
    return pair[1] if language == "en" else pair[0]


def _group_phrase(model: dict, language: str) -> str:
    values = []
    for key in ("x_variants", "y_variants", "r_variants"):
        for smiles in (model.get(key) or {}).values():
            values.append(_fragment_name(str(smiles), language))
    return ", ".join(values)


def _model_sentence(model: dict, language: str, bundle: dict) -> str:
    ids = _covered_labels(model, bundle, language)
    groups = _group_phrase(model, language)
    if language == "en":
        sentence = f"The narrow formula covers compounds {ids}."
        if groups:
            sentence += f" Observed groups: {groups}."
        return sentence
    sentence = f"Узкая формула покрывает соединения {ids}."
    if groups:
        sentence += f" Наблюдаемые группы: {groups}."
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
    if language == "en":
        system = (
            "Retell only these quotations in English. Keep every number. "
            "Do not add numbers, patents, compound numbers, or reaction names."
        )
    else:
        system = (
            "Перескажи только эти цитаты по-русски. Сохрани каждое число. "
            "Не добавляй числа, патенты, номера соединений и названия реакций."
        )
    answer = provider.complete(system, text)
    if not answer or not _same_number_set(answer, text) or _adds_our_compound(answer, text) or _added_reaction(answer, text):
        return text
    return answer.strip()


def _same_number_set(answer: str, source: str) -> bool:
    source_numbers = {_norm(item) for item in re.findall(r"\d+(?:[.,]\d+)?", source)}
    answer_numbers = {_norm(item) for item in re.findall(r"\d+(?:[.,]\d+)?", answer)}
    return answer_numbers == source_numbers


def _added_reaction(answer: str, source: str) -> bool:
    names = ("suzuki", "сузуки", "buchwald", "sonogashira", "heck", "negishi", "stille", "mitsunobu", "мицунобу")
    folded_answer = answer.lower()
    folded_source = source.lower()
    return any(name in folded_answer and name not in folded_source for name in names)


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
    for values in (handoff.get("variables") or {}).values():
        for smiles in values:
            groups.append(_fragment_name(str(smiles), language))
    extra = ""
    if groups:
        if language == "en":
            extra = " Observed groups: " + ", ".join(groups) + "."
        else:
            extra = " Наблюдаемые группы: " + ", ".join(groups) + "."
    missing = _unmeasured_labels(bundle, handoff.get("covered_compound_ids") or [], language)
    if language == "en":
        sentence = (
            f"The selected formula covers compounds {labels}."
            f"{extra} "
            "The claim does not add structures beyond those rebuilt from this formula."
        )
        if missing:
            sentence += f" No IC50 is recorded for {missing}."
        return sentence
    sentence = (
        f"Выбранная формула покрывает соединения {labels}."
        f"{extra} "
        "Пункт не добавляет структуры сверх тех, которые эта формула собирает обратно."
    )
    if missing:
        sentence += f" Для {missing} измеренного IC50 нет."
    return sentence


def _unmeasured_labels(bundle: dict, covered: list[str], language: str) -> str:
    present = set()
    for row in bundle["scientific_data"].get("results") or []:
        if row.get("availability") == "PRESENT":
            present.add(row.get("compound_id"))
    labels = []
    by_id = {item["id"]: item for item in bundle["scientific_data"]["compounds"]}
    for compound_id in covered:
        if compound_id in present:
            continue
        compound = by_id.get(compound_id)
        if compound is None:
            labels.append(compound_id)
            continue
        patent, lab = patent_and_lab(compound)
        if language == "en":
            labels.append(f"compound {patent}" if patent == lab else f"compound {patent} (laboratory number {lab})")
        else:
            labels.append(f"соединения {patent}" if patent == lab else f"соединения {patent} (лабораторный номер {lab})")
    return ", ".join(labels)


def _translate_review(text: str, provider) -> str | None:
    system = (
        "Translate the laboratory remarks into English. Keep every number. "
        "Do not add numbers, patents, compound numbers, or reaction names."
    )
    answer = provider.complete(system, text)
    if not answer or not _same_number_set(answer, text) or _adds_our_compound(answer, text) or _added_reaction(answer, text):
        return None
    return answer.strip()


def _review(bundle: dict, language: str) -> str:
    findings = []
    for item in bundle.get("validation_feedback") or []:
        sentence = re.sub(r"^R\d+\s+", "", item.get("description") or "")
        if sentence:
            findings.append(sentence)
    if language == "en":
        lines = ["Laboratory remarks, without internal rule codes:"]
        lines.extend(findings)
        if bundle.get("unresolved_relationships"):
            lines.append("Unresolved links are not stated as confirmed facts in the examples.")
        lines.append(_hypothesis_line(bundle, "en"))
        lines.append("The coded remarks remain in findings.json.")
        return "\n".join(lines)
    lines = ["Замечания к опытам:"]
    lines.extend(findings)
    if bundle.get("unresolved_relationships"):
        lines.append("Неразрешённые связи не включены в примеры как подтверждённые факты.")
    lines.append(_hypothesis_line(bundle, "ru"))
    return "\n".join(lines)


def _aim_lines(language: str, problem: str, result: str, bundle: dict) -> list[str]:
    problem = _kept_statement(problem, bundle)
    result = _kept_statement(result, bundle)
    if language == "en":
        lines = []
        if problem:
            lines.append("Technical problem, as stated by the user: " + problem)
        if result:
            lines.append("Technical result, as stated by the user: " + result)
        if lines and (not problem or not result):
            lines.append("The part that was not typed has no source in the files.")
        return lines or ["The technical problem and the technical result are not stated: there is no separate source for them."]
    lines = []
    if problem:
        lines.append("Задача изобретения, как её задал пользователь: " + problem)
    if result:
        lines.append("Технический результат, как его задал пользователь: " + result)
    if lines and (not problem or not result):
        lines.append("То, что не вписано, в исходных файлах отдельно не задано.")
    return lines or ["Задача изобретения и технический результат не заданы: отдельного источника для них нет."]


def _kept_statement(text: str, bundle: dict) -> str:
    text = (text or "").strip()
    if not text or numbers_outside_bundle(text, bundle):
        return ""
    return text


def _patent_of(bundle: dict, compound_id: str) -> str:
    compound = next((item for item in bundle["scientific_data"]["compounds"] if item["id"] == compound_id), None)
    if compound is None:
        return compound_id.removeprefix("C")
    patent, _lab = patent_and_lab(compound)
    return patent


def _hypothesis_detail(lead: str, cell_higher: list[str], enzyme_only: list[str], language: str) -> str:
    parts = [lead]
    if cell_higher:
        joined = ", ".join(cell_higher)
        if language == "en":
            parts.append(f"Where both values were measured, the cellular IC50 is higher for compounds {joined}.")
        else:
            parts.append(f"Где измерены оба значения, клеточный IC50 выше у соединений {joined}.")
    if enzyme_only:
        joined = ", ".join(enzyme_only)
        if language == "en":
            parts.append(f"Compounds {joined} have an enzymatic IC50 and no cellular IC50, so they stay out of that comparison.")
        else:
            parts.append(f"У соединений {joined} есть ферментный IC50 и нет клеточного, поэтому в это сравнение они не входят.")
    return " ".join(parts)


def _hypothesis_line(bundle: dict, language: str = "ru") -> str:
    paired = []
    cell_higher = []
    enzyme_only = []
    by_compound: dict[str, dict[str, float]] = {}
    for row in bundle["scientific_data"].get("results") or []:
        if row.get("availability") != "PRESENT" or row.get("value") is None:
            continue
        by_compound.setdefault(row["compound_id"], {})[row["assay_id"]] = float(row["value"])
    for compound_id, values in by_compound.items():
        if "usp1_enzymatic" in values and "cell_proliferation" in values:
            paired.append((values["usp1_enzymatic"], values["cell_proliferation"]))
            if values["cell_proliferation"] > values["usp1_enzymatic"]:
                cell_higher.append(_patent_of(bundle, compound_id))
        elif "usp1_enzymatic" in values:
            enzyme_only.append(_patent_of(bundle, compound_id))
    if len(paired) < 3:
        if language == "en":
            return "The hypothesis was not checked: there are too few pairs with both enzymatic and cellular IC50."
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
        if language == "en":
            return _hypothesis_detail(
                "Hypothesis, not an experimental fact: where both IC50 values were measured, "
                "a lower enzymatic IC50 more often goes with a lower cellular IC50.",
                cell_higher,
                enzyme_only,
                "en",
            )
        return _hypothesis_detail(
            "Гипотеза, не экспериментальный факт: где измерены оба IC50, "
            "меньший ферментный IC50 чаще совпадает с меньшим клеточным IC50.",
            cell_higher,
            enzyme_only,
            "ru",
        )
    if language == "en":
        return "The hypothesis is not supported by the measured pairs: a lower enzymatic IC50 does not more often go with a lower cellular IC50."
    return "Гипотеза не подтвердилась на имеющихся парах: меньший ферментный IC50 не чаще совпадает с меньшим клеточным."


def _polish(draft: dict, provider, language: str) -> dict | None:
    if provider is None:
        return None
    system = (
        "Верни только JSON с ключами summary, detailed_description, examples, claims. "
        "Сохрани каждое число и не добавляй новых. "
        "Не добавляй названия реакций, которых нет в тексте. "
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
    if not _same_numbers(draft, candidate) or _added_reaction(_join(candidate), _join(draft)):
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
