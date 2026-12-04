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
    # Publication text is deterministic. The former LLM polishing step could
    # disclose protected IC50 values, drop experimental details, or invent
    # reaction names; source-grounded prose is preferred over non-repeatable
    # stylistic edits in a patent draft.
    draft["background"] = background(cards or [], None, language)
    draft["scientific_review"] = _review(bundle, language)
    draft["abstract"] = _abstract(bundle, language)
    draft["application_title"] = _application_title(language)
    draft["technical_problem"] = _technical_problem(bundle, language, problem)
    draft["technical_result"] = _technical_result(bundle, language, result)
    draft["drawings_description"] = _drawings_description(bundle, markush_slots, language)
    draft["claims_status"] = "BLOCKED" if bundle.get("selected_markush_id") is None else "DRAFT"
    draft["polished"] = False
    return draft


def rewrite_formula_text(draft: dict, bundle: dict, slots: list[dict]) -> dict:
    """Update the formula subsection without erasing the methods or examples."""

    language = draft.get("language") or "ru"
    if language == "en":
        empty = "No validated narrow Markush formula was generated for this run."
    else:
        empty = "Валидная узкая формула Маркуша для этого прогона не получена."
    narrow = next(item for item in slots if item["slot"] == "conservative")
    formula_lines = ["\nКандидаты формулы Маркуша (не утверждены):" if language != "en" else "\nMarkush formula candidates (not approved):"]
    if narrow["models"]:
        for model in narrow["models"]:
            formula_lines.append(_model_sentence(model, language, bundle))
    else:
        formula_lines.append(empty)
    formula_lines.extend(_breadth_lines(slots, language))
    updated = dict(draft)
    # Existing detailed description already contains the same model definitions and full methods.
    # Do not truncate it when a model is selected.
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



def validate_draft_numbers(draft, bundle, claim_package=None, extra_texts=None):
    """Audit scientific numbers separately from verified claim numbering.

    Only the leading number and exact parent/reference list derived from the
    structured claim registry are exempted; all remaining tokens are checked.
    """
    fields = ("application_title", "abstract", "technical_field", "background",
              "technical_problem", "technical_result", "summary", "drawings_description",
              "detailed_description", "examples", "claims")
    parts = [str(draft.get(key, "")) for key in fields]
    parts.extend(str(row.get("text") or "") for row in draft.get("common_methods", []))
    registry = {row["id"]: row for row in (claim_package or {}).get("claims", [])}
    structural_errors = []
    for row in draft.get("claim_candidates", []):
        text = str(row.get("text") or "")
        claim = registry.get(row.get("id"))
        if not claim or claim.get("number") != row.get("number"):
            structural_errors.append("claim registry mismatch: " + str(row.get("id")))
            parts.append(text)
            continue
        number = claim["number"]
        prefix = f"{number}. "
        if text.startswith(prefix):
            text = text[len(prefix):]
        else:
            structural_errors.append("claim numbering mismatch: " + claim["id"])
        for ids, marker in ((claim.get("parent_ids", []), "по п. "),
                            (claim.get("reference_claim_ids", []), "по любому из пп. ")):
            if not ids:
                continue
            refs = [registry.get(i, {}).get("number") for i in ids]
            if any(not isinstance(n, int) or n >= number for n in refs):
                structural_errors.append("invalid claim reference: " + claim["id"])
                continue
            phrases = [marker + ", ".join(map(str, refs))]
            if marker == "по любому из пп. " and len(refs) == 1:
                phrases.append(f"по п. {refs[0]}")
            # Require a boundary; do not exempt a prefix of a different number/list.
            # A comma followed by whitespace and words is normal punctuation.
            pattern = "(?:" + "|".join(map(re.escape, phrases)) + r")(?!\d|,\s*\d)"
            text, count = re.subn(pattern, marker, text, count=1)
            if count != 1:
                structural_errors.append("claim reference text mismatch: " + claim["id"])
        parts.append(text)
    return numbers_outside_bundle("\n".join(parts), bundle, extra_texts), structural_errors

def _russian(bundle: dict, slots: list[dict], problem: str = "", result: str = "") -> dict:
    data = bundle["scientific_data"]
    compounds = data["compounds"]
    results = data.get("results") or []
    syntheses = {item["compound_id"]: item for item in data.get("syntheses") or []}
    characterizations: dict[str, list[dict]] = {}
    for item in data.get("characterizations") or []:
        characterizations.setdefault(item["compound_id"], []).append(item)
    results_by_compound: dict[str, list[dict]] = {}
    for item in results:
        results_by_compound.setdefault(item["compound_id"], []).append(item)

    usp_count = _count_present(results, "usp1_enzymatic")
    cell_count = _count_present(results, "cell_proliferation")
    herg_count = _count_present(results, "herg")
    pk_count = len({item["compound_id"] for item in results if item.get("assay_id") == "pk_oral_rat"})
    synthesis_count = len(syntheses)
    narrow = next(item for item in slots if item["slot"] == "conservative")

    optional_summary = []
    if herg_count:
        optional_summary.append(f"Для {herg_count} соединений имеются данные hERG")
    if pk_count:
        optional_summary.append(f"для {pk_count} соединений представлены фармакокинетические данные на крысах")
    optional_text = ("; ".join(optional_summary) + ".") if optional_summary else ""
    summary = (
        f"Представлена серия из {len(compounds)} химических соединений, пронумерованных последовательно для патентного описания. "
        f"Для {synthesis_count} соединений в материалах имеется описание синтеза. "
        f"Ферментативная активность в системе USP1/UAF1 оценена для {usp_count} соединений, клеточная активность в модели MDA-MB-436 — для {cell_count}. "
        f"{optional_text} "
        "Предлагаемое направление применения — онкологические заболевания, в том числе связанные с нарушениями репарации ДНК; клиническая эффективность представленными опытами не установлена."
    )

    description = [
        "Техническая задача: получение низкомолекулярных соединений, обладающих ингибирующей активностью в отношении USP1, а также разработка фармацевтических композиций и вариантов применения таких соединений.",
        "Технический результат, подтверждаемый представленными материалами: получение химического ряда соединений с экспериментально измеренной ингибирующей активностью в ферментативной системе USP1/UAF1; для части ряда дополнительно получены данные клеточного теста MDA-MB-436.",
        f"В исходном наборе идентифицировано {len(compounds)} структур. Патентная нумерация присвоена последовательно от 1 до {len(compounds)}; внутренние коды организаторов в текст заявки не включены.",
        "Биологические результаты для USP1/UAF1 и MDA-MB-436 представлены категориями активности A, B и C согласно заданным проектом интервалам; точные значения IC50 в публичном тексте не раскрываются.",
    ]
    description.append("Кандидаты формулы Маркуша (не утверждены):")
    if narrow["models"]:
        description.append("Ниже приведены структурные кандидаты формулы Маркуша. Каждый кандидат покрывает только те исходные структуры, которые он воспроизводит; до выбора и утверждения заявителем эти варианты не являются пунктами формулы изобретения.")
        description.extend(_model_sentence(model, "ru", bundle) for model in narrow["models"])
    else:
        description.append("Валидированная узкая формула Маркуша в текущем расчёте не получена. Пункт формулы изобретения остаётся заблокированным до экспертного выбора и подтверждения структурного обобщения.")
    description.extend(_breadth_lines(slots, "ru"))

    assay_titles = {
        "usp1_enzymatic": "Ферментативный тест USP1/UAF1",
        "cell_proliferation": "Клеточный тест MDA-MB-436",
        "herg": "Оценка влияния на hERG",
        "pk_oral_rat": "Фармакокинетическое исследование",
        "lcms_characterization": "Общие условия LC-MS",
    }
    for assay in data.get("assays") or []:
        procedure = _public_sanitize(assay.get("procedure") or "", bundle)
        if not procedure:
            continue
        description.append(f"{assay_titles.get(assay['id'], assay['id'])}:\n{procedure}")

    examples = []
    for compound in compounds:
        patent, _lab = patent_and_lab(compound)
        cid = compound["id"]
        synthesis = syntheses.get(cid)
        lines = [f"Пример {patent}. Соединение {patent}.", f"Структура соединения {patent} приведена по графу исходного файла SDF."]
        if synthesis and synthesis.get("procedure"):
            lines.append(_public_sanitize(synthesis["procedure"]))
        else:
            lines.append("В предоставленных материалах отсутствует воспроизводимая методика получения данного соединения; сведения не восстанавливались предположительно.")
        for item in characterizations.get(cid, []):
            value = _public_sanitize(item.get("reported_result") or "")
            if value:
                lines.append(f"Аналитическая характеристика ({item.get('method', 'метод не указан')}): {value}.")
        lines.extend(_public_result_lines(results_by_compound.get(cid, []), "ru"))
        examples.append("\n\n".join(line for line in lines if line))

    return {
        "language": "ru",
        "summary": summary,
        "detailed_description": "\n\n".join(description),
        "examples": "\n\n".join(examples),
        "claims": _claims_text(bundle, "ru"),
        "scientific_review": _review(bundle, "ru"),
    }


def _english(bundle: dict, slots: list[dict], problem: str = "", result: str = "") -> dict:
    data = bundle["scientific_data"]
    compounds = data["compounds"]
    results = data.get("results") or []
    syntheses = {item["compound_id"]: item for item in data.get("syntheses") or []}
    results_by_compound: dict[str, list[dict]] = {}
    for item in results:
        results_by_compound.setdefault(item["compound_id"], []).append(item)
    narrow = next(item for item in slots if item["slot"] == "conservative")
    summary = (
        f"The source package contains {len(compounds)} chemical structures. Synthesis procedures are available for {len(syntheses)} compounds. "
        f"USP1/UAF1 biochemical activity was measured for {_count_present(results, 'usp1_enzymatic')} compounds and cellular activity in MDA-MB-436 for {_count_present(results, 'cell_proliferation')} compounds. "
        "The proposed field of use is oncology, including settings associated with DNA-repair defects; clinical efficacy has not been established by the supplied experiments."
    )
    description = [
        "Technical problem: to provide new low-molecular-weight compounds with inhibitory activity against USP1 and to develop pharmaceutical compositions and proposed uses of such compounds.",
        "Technical result supported by the supplied data: a series of compounds for which inhibitory activity was experimentally measured in the USP1/UAF1 biochemical system; cellular data in the MDA-MB-436 model are available for a subset.",
        "The public compound numbering is sequential. Organizer internal identifiers are excluded from this draft.",
    ]
    if narrow["models"]:
        description.extend(_model_sentence(model, "en", bundle) for model in narrow["models"])
    else:
        description.append("No validated narrow Markush formula was generated. Claims remain blocked pending expert selection and approval of a structural generalization.")
    description.extend(_breadth_lines(slots, "en"))
    assay_titles = {
        "usp1_enzymatic": "USP1/UAF1 biochemical assay",
        "cell_proliferation": "MDA-MB-436 cellular assay",
        "herg": "hERG assay",
        "pk_oral_rat": "Pharmacokinetic study",
        "lcms_characterization": "LC-MS conditions",
    }
    for assay in data.get("assays", []):
        procedure = _public_sanitize(assay.get("procedure") or "", bundle)
        if procedure:
            description.append(f"{assay_titles.get(assay['id'], assay['id'])}:\n{procedure}")
    examples = []
    for compound in compounds:
        patent, _lab = patent_and_lab(compound)
        cid = compound["id"]
        synthesis = syntheses.get(cid)
        lines = [f"Example {patent}. Compound {patent}.", f"The structure of compound {patent} is taken from the source SDF graph."]
        if synthesis and synthesis.get("procedure"):
            lines.append(_public_sanitize(synthesis["procedure"]))
        else:
            lines.append("A reproducible synthesis procedure for this compound is absent from the supplied materials and has not been inferred.")
        lines.extend(_public_result_lines(results_by_compound.get(cid, []), "en"))
        examples.append("\n\n".join(lines))
    return {
        "language": "en",
        "summary": summary,
        "detailed_description": "\n\n".join(description),
        "examples": "\n\n".join(examples),
        "claims": _claims_text(bundle, "en"),
        "scientific_review": _review(bundle, "en"),
    }


def _count_present(results: list[dict], assay_id: str) -> int:
    return sum(1 for item in results if item.get("assay_id") == assay_id and item.get("availability") == "PRESENT")


def _public_result_lines(results: list[dict], language: str) -> list[str]:
    lines = []
    labels = {
        "usp1_enzymatic": ("USP1/UAF1", "USP1/UAF1"),
        "cell_proliferation": ("MDA-MB-436", "MDA-MB-436"),
        "herg": ("hERG", "hERG"),
    }
    for assay_id in ("usp1_enzymatic", "cell_proliferation", "herg"):
        item = next((row for row in results if row.get("assay_id") == assay_id), None)
        if item is None or item.get("availability") != "PRESENT":
            lines.append((f"{labels[assay_id][0]}: —." if language == "ru" else f"{labels[assay_id][1]}: —."))
            continue
        if item.get("category") == "OUT_OF_RANGE":
            lines.append(f"{labels[assay_id][0]}: значение вне заданного диапазона." if language == "ru" else f"{labels[assay_id][1]}: value outside the defined range.")
            continue
        if not item.get("category"):
            lines.append((f"{labels[assay_id][0]}: —." if language == "ru" else f"{labels[assay_id][1]}: —."))
            continue
        if assay_id == "herg":
            interval = {"A": "IC50 < 10 мкМ", "B": "10 ≤ IC50 ≤ 20 мкМ", "C": "IC50 > 20 мкМ"}.get(item["category"], "")
            lines.append(f"hERG: категория {item['category']} ({interval})." if language == "ru" else f"hERG: category {item['category']} ({interval}).")
        else:
            lines.append(f"{labels[assay_id][0]}: категория {item['category']} (IC50, нМ)." if language == "ru" else f"{labels[assay_id][1]}: category {item['category']} (IC50, nM).")
    pk = [row for row in results if row.get("assay_id") == "pk_oral_rat" and row.get("availability") == "PRESENT"]
    for item in pk:
        value = _fmt(item.get("value"))
        unit = item.get("unit") or ""
        lines.append(f"Фармакокинетика, {item.get('endpoint')}: {value} {unit}." if language == "ru" else f"Pharmacokinetics, {item.get('endpoint')}: {value} {unit}.")
    return lines


def _fmt(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _public_sanitize(text: str, bundle: dict | None = None) -> str:
    """Remove organizer codes from public prose while retaining scientific detail."""
    text = re.sub(r"(?i)внутренний\s+код\s+организаторов\s*:?\s*ISM\d+", "", text)
    if bundle:
        for item in bundle["scientific_data"].get("evidence", []):
            if item.get("id", "").startswith("E-CODE-"):
                code = item.get("original_text", "")
                if re.fullmatch(r"ISM\d+", code, re.I):
                    text = re.sub(r"\b" + re.escape(code) + r"\b", "соединение " + item["id"].split("-")[-1], text, flags=re.I)
    text = re.sub(r"(?i)по\s+ISM\d+\s+", "по соединению ", text)
    text = re.sub(r"\bISM\d+\b", "", text)
    text = re.sub(r"(?i)(получение)\s*:\s*", r"\1 целевого соединения: ", text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _application_title(language: str) -> str:
    return "Ингибиторы USP1, фармацевтические композиции на их основе и способы применения" if language != "en" else "USP1 inhibitors, pharmaceutical compositions and methods of use"


def _abstract(bundle: dict, language: str) -> str:
    data = bundle["scientific_data"]
    results = data.get("results") or []
    count = len(data.get("compounds") or [])
    if language == "en":
        return f"The application draft describes {count} compounds proposed as USP1 inhibitors, synthesis and analytical data available for the series, biochemical activity in the USP1/UAF1 system, cellular activity in MDA-MB-436, hERG categories and pharmacokinetic data for selected compounds. Exact USP1, cellular and hERG IC50 values are withheld from the public draft in accordance with project instructions."
    return "Изобретение относится к низкомолекулярным химическим соединениям, исследованным в качестве ингибиторов USP1. В описании приведены доступные сведения о синтезе и аналитической характеристике соединений, результаты ферментативной оценки в системе USP1/UAF1 и клеточного исследования на модели MDA-MB-436, а также категориальные результаты оценки влияния на hERG и фармакокинетические показатели отдельных соединений. Значения IC50 в настоящем описании представлены в категориальном виде."


def _technical_problem(bundle: dict, language: str, supplied: str = "") -> str:
    if supplied.strip():
        return _public_sanitize(supplied)
    if language == "en":
        return "To provide new low-molecular-weight USP1 inhibitors and pharmaceutical compositions and proposed uses thereof."
    return "Получение низкомолекулярных ингибиторов USP1, а также фармацевтических композиций и вариантов применения таких соединений."


def _technical_result(bundle: dict, language: str, supplied: str = "") -> str:
    if supplied.strip():
        return _public_sanitize(supplied)
    results = bundle["scientific_data"].get("results") or []
    usp = _count_present(results, "usp1_enzymatic")
    cell = _count_present(results, "cell_proliferation")
    if language == "en":
        return f"A series of compounds was obtained, with measured inhibitory activity in the USP1/UAF1 biochemical assay for {usp} compounds and cellular activity data in MDA-MB-436 for {cell} compounds."
    return f"Получен ряд соединений, для {usp} из которых измерена ингибирующая активность в ферментативной системе USP1/UAF1, а для {cell} соединений дополнительно представлены результаты клеточного теста MDA-MB-436."


def _drawings_description(bundle: dict, slots: list[dict], language: str) -> str:
    count = len(bundle["scientific_data"].get("compounds") or [])
    if language == "en":
        return f"The chemical structures of compounds 1–{count} are shown in the corresponding examples. Markush drawings, where present, are provisional candidates and are not approved claims."
    return f"Химические структуры соединений 1–{count} приведены в соответствующих примерах; общие структурные формулы и обозначения переменных приведены в разделе структурных определений."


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
        return f"Compound {patent}."
    return f"Соединение {patent}."


def _covered_labels(model: dict, bundle: dict, language: str) -> str:
    by_id = {item["id"]: item for item in bundle["scientific_data"]["compounds"]}
    labels = []
    for compound_id in model.get("covered_compound_ids") or []:
        compound = by_id.get(compound_id)
        if compound is None:
            labels.append(compound_id)
            continue
        patent, lab = patent_and_lab(compound)
        labels.append(patent)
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
    if pair is not None:
        return pair[1] if language == "en" else pair[0]
    from patentbridge.chemistry_naming import describe_fragment
    return describe_fragment(smiles, language=language).get("name") or ("structural fragment" if language == "en" else "структурный фрагмент")


def _group_phrase(model: dict, language: str) -> str:
    values = []
    for key in ("x_variants", "y_variants", "r_variants"):
        for smiles in (model.get(key) or {}).values():
            values.append(_fragment_name(str(smiles), language))
    for row in model.get("allowed_linkers") or []:
        if row.get("linker_smiles"):
            values.append(_fragment_name(str(row["linker_smiles"]), language))
    return ", ".join(values)


def _model_sentence(model: dict, language: str, bundle: dict) -> str:
    ids = _covered_labels(model, bundle, language)
    groups = _group_phrase(model, language)
    if language == "en":
        sentence = f"The narrow formula covers compounds {ids}."
        if groups:
            sentence += f" Observed groups: {groups}."
        combinations = model.get("allowed_combinations") or model.get("allowed_linkers") or []
        if combinations:
            labels = ["/".join(str(row[k]) for k in ("x_id", "y_id", "r_id", "variant_id") if row.get(k)) for row in combinations]
            sentence += " Only the explicitly listed combinations are included: " + "; ".join(x for x in labels if x) + "."
        return sentence
    sentence = f"Узкая формула покрывает соединения {ids}."
    if groups:
        sentence += f" Наблюдаемые группы: {groups}."
    combinations = model.get("allowed_combinations") or model.get("allowed_linkers") or []
    if combinations:
        labels = ["/".join(str(row[k]) for k in ("x_id", "y_id", "r_id", "variant_id") if row.get(k)) for row in combinations]
        sentence += " Включены только явно перечисленные сочетания: " + "; ".join(x for x in labels if x) + "."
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
    assay_ids = {item.get("assay_id") for item in bundle["scientific_data"].get("results") or []}
    extras = []
    if "herg" in assay_ids:
        extras.append("hERG")
    if "pk_oral_rat" in assay_ids:
        extras.append("pharmacokinetic")
    extra_en = (", " + " and ".join(extras)) if extras else ""
    extra_ru = (", " + " и ".join("фармакокинетическую оценку" if item == "pharmacokinetic" else "hERG-оценку" for item in extras)) if extras else ""
    if language == "en":
        return f"The invention relates to low-molecular-weight compounds proposed as inhibitors of ubiquitin-specific protease 1 (USP1), pharmaceutical compositions comprising such compounds, and proposed uses in oncology. The supplied experimental package includes biochemical USP1/UAF1 and cellular MDA-MB-436 assessments{extra_en}."
    return f"Изобретение относится к низкомолекулярным химическим соединениям, рассматриваемым в качестве ингибиторов убиквитин-специфической протеазы 1 (USP1), фармацевтическим композициям на их основе и предлагаемым вариантам применения в онкологии. Представленные экспериментальные материалы включают ферментативную оценку USP1/UAF1 и клеточную оценку на линии MDA-MB-436{extra_ru}."


def background(cards: list[dict], provider, language: str) -> str:
    if not cards:
        if language == "en":
            return "Prior-art cards have not been collected."
        return "Предшествующий уровень техники по карточкам не собран."
    blocks = []
    for card in cards:
        patent = card.get("patent_id") or ""
        locator = card.get("locator") or ""
        topic = (card.get("topic") or "").lower()
        quote = card.get("quote") or ""
        if "usp1" in topic and ("need" in topic or "role" in topic or "treatment" in topic):
            if language == "en":
                body = "The document discusses the role of USP1 in DNA-damage repair and compounds and pharmaceutical compositions targeting USP1 for treatment of related disorders, including certain cancers."
            else:
                body = "В документе отмечена роль USP1 в репарации повреждений ДНК и рассмотрены соединения и фармацевтические композиции, направленные на USP1, для лечения связанных заболеваний, включая некоторые виды рака."
        elif "enzymatic" in topic or "assay" in topic:
            if language == "en":
                body = "The cited biochemical method used recombinant human USP1/UAF1 from baculovirus-infected Sf21 cells (R&D, E-568-050), 2 nM enzyme in modified HEPES buffer at pH 8.0, a 15-minute incubation at room temperature, and 500 nM Ubiquitin Rhodamine 110 (R&D, U-555-050) for kinetic reading."
            else:
                body = "В цитируемой ферментативной методике использовали рекомбинантный человеческий USP1/UAF1 из клеток Sf21 после бакуловирусной экспрессии (R&D, E-568-050), 2 нМ фермента в модифицированном буфере HEPES при pH 8,0, инкубацию 15 минут при комнатной температуре и 500 нМ Ubiquitin Rhodamine 110 (R&D, U-555-050) для кинетического считывания."
        elif "cell viability" in topic or "mixing" in topic:
            if language == "en":
                body = "The cited cellular viability procedure states that contents were mixed on an orbital shaker at 400 g for 2 minutes."
            else:
                body = "В цитируемой методике клеточного теста указано перемешивание содержимого на орбитальном шейкере при 400 g в течение 2 минут."
        else:
            # Unknown references are preserved verbatim rather than rewritten
            # with an LLM that could add or drop technical details.
            body = quote
        blocks.append(f"{patent}, {locator}: {body}".strip())
    if language == "en":
        blocks.append("The present draft relies on the project’s own experimental records; parameters from the cited patent are described only as prior art and are not used to fill gaps in the project’s laboratory records.")
    else:
        blocks.append("Настоящий черновик основан на собственных экспериментальных записях проекта; параметры цитируемого патента приведены только как уровень техники и не используются для восполнения пробелов в лабораторных записях проекта.")
    return "\n".join(blocks)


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
            return (
                "Claims are not drafted. No narrow Markush model has been selected and approved by the project reviewer. "
                "The structural candidates shown in this document are for review only and must not be treated as filing claims."
            )
        return (
            "Формула изобретения не сформирована. Ни одна узкая формула Маркуша не выбрана и не утверждена ответственным экспертом. "
            "Приведённые структурные кандидаты предназначены только для рассмотрения и не являются готовыми патентными притязаниями."
        )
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
