"""Evidence-grounded patent prose enrichment for the v2.2 pipeline."""

from __future__ import annotations

import re

from patentbridge.chemistry_naming import variable_definitions
from patentbridge.draft import _public_result_lines, _public_sanitize, patent_and_lab
from patentbridge.claims.generator import claim_text_for_docx


def _summary(bundle: dict, markush_slots: list[dict], language: str) -> str:
    data = bundle.get("scientific_data", {})
    measured = {r.get("assay_id") for r in data.get("results", []) if r.get("value") is not None and r.get("availability") == "PRESENT"}
    if language == "en":
        parts = ["The disclosure relates to a series of low-molecular-weight compounds investigated as USP1 inhibitors. The examples provide the available synthesis and analytical-characterisation data."]
        descriptions = {"usp1_enzymatic": "USP1/UAF1 biochemical activity", "cell_proliferation": "MDA-MB-436 cellular activity", "herg": "hERG activity", "pk_oral_rat": "rat pharmacokinetic parameters"}
        if measured.intersection(descriptions):
            parts.append("Experimental data are provided for " + "; ".join(v for k,v in descriptions.items() if k in measured) + ".")
        parts.append("Clinical efficacy and therapeutic safety have not been established.")
    else:
        parts = ["Раскрытие относится к серии низкомолекулярных соединений, исследованных в качестве ингибиторов USP1. В примерах приведены имеющиеся сведения о получении соединений и их аналитической характеристике."]
        descriptions = {"usp1_enzymatic": "ферментативной активности USP1/UAF1", "cell_proliferation": "клеточной активности в модели MDA-MB-436", "herg": "влиянии на hERG", "pk_oral_rat": "фармакокинетических показателях у крыс"}
        if measured.intersection(descriptions):
            parts.append("Представлены экспериментальные данные о " + "; ".join(v for k,v in descriptions.items() if k in measured) + ".")
        parts.append("Клиническая эффективность и терапевтическая безопасность не установлены.")
    return " ".join(parts)


def _formalize_procedure(text: str, bundle: dict | None = None) -> str:
    """Turn obvious notebook-style fragments into impersonal technical prose.

    This is deliberately a small, auditable phrase map. It does not invent
    missing conditions or change numerical values.
    """
    value = _public_sanitize(str(text or ""), bundle)
    replacements = [
        ("при комнатной температуры", "при комнатной температуре"),
        ("при комнатной температуре (комнатной температуры)", "при комнатной температуре"),
        ("Получение соединение ", "Получение соединения "),
        ("sum of reported integrals", "сумма указанных интегралов"),
        ("IC50 выгрузил в отдельный Excel, там всё в мкМ.", "Значения IC50 представлены в таблице результатов в мкМ."),
        ("IC50 на втором листе, всё в нМ.", "Значения IC50 представлены в нМ."),
        ("Последний участок нужен для хвостового тока, по нему и считаем ингибирование.", "На последнем участке регистрировали хвостовой ток для расчёта ингибирования."),
        ("Первые 0,4 мин держим состав", "В течение первых 0,4 мин состав поддерживали постоянным"),
        ("Первые 0,4 мин без изменения", "В течение первых 0,4 мин состав не изменяли"),
        ("hERG — рабочая запись", "Регистрация токов hERG"),
        ("LC-MS — настройки прибора", "Условия хромато-масс-спектрометрии"),
        ("По синтезам работали на одном и том же приборе, меняли только начальный состав элюента.", "Для анализа использовали один прибор с различным начальным составом элюента."),
        ("На каждое по 6 самцов крыс", "В каждой группе использовали по 6 самцов крыс"),
        ("Перед введением голодание ночь.", "Перед введением животных выдерживали без корма в течение ночи."),
        ("Белок / реактивы:", "Белок и реагенты:"),
        ("Буфер модиф. HEPES", "Модифицированный буфер HEPES"),
        ("Концентрации рабочие:", "Рабочие концентрации:"),
        ("Как ставили тест:", "Порядок проведения испытания:"),
        ("Тест с соединениями:", "Исследование с соединениями проводили следующим образом:"),
        ("Сначала соединение или растворитель с белком, 20 мин при комнатной температуре.", "На первом этапе соединение или растворитель инкубировали с белком в течение 20 мин при комнатной температуре."),
        ("Субстрат на этом этапе ещё не добавляли.", "Субстрат на указанном этапе не добавляли."),
        ("После добавления субстрата сразу начинали кинетическое считывание.", "После добавления субстрата незамедлительно начинали кинетическую регистрацию сигнала."),
        ("Смотрим не конечную интенсивность, а наклон кривой флуоресценции.", "В качестве аналитического показателя использовали наклон кинетической кривой флуоресценции, а не конечную интенсивность сигнала."),
        ("ML-323 — референс.", "В качестве референсного ингибитора использовали ML-323."),
        ("Для него и для наших соединений зависимости от концентрации обрабатывали нелинейной регрессией в Prism (GraphPad).", "Зависимости «концентрация–эффект» для референсного и исследуемых соединений анализировали методом нелинейной регрессии в GraphPad Prism."),
        ("Концентрации белка и субстрата выше — конечные в реакции.", "Указанные концентрации белка и субстрата соответствовали конечным концентрациям в реакционной смеси."),
        ("Пассировали при субконфлюэнтности, трипсин.", "Пассирование проводили при субконфлюэнтном состоянии культуры с использованием трипсина."),
        ("Планшеты 384 лунки.", "Использовали 384-луночные планшеты."),
        ("Сначала посев, сутки (24 ч) на прикрепление.", "После посева клетки инкубировали в течение 24 ч для прикрепления."),
        ("Потом добавляли соединения через ECHO, не в момент посева.", "Соединения вносили с использованием дозатора ECHO после периода прикрепления, а не одновременно с посевом."),
        ("Отдельно: 24 ч до добавления соединений, 7 суток уже на соединениях.", "Предварительный период до внесения соединений составлял 24 ч, продолжительность экспозиции соединениями — 7 суток."),
        ("В этой постановке были соединение 15 и соединение 27.", "Фармакокинетическое исследование проводили для соединений 15 и 27."),
        ("Для обоих соединений одна и та же доза, по этому поводу ничего менять не надо.", "Для обоих соединений использовали одинаковую дозу."),
        ("По соединение 21 результата в сводке нет.", "Для соединения 21 результат в сводной таблице отсутствует."),
        ("В записях химиков смотрите начальный процент водной фазы, по нему понятно, каким градиентом снимали.", "Выбор градиента определяли по начальному содержанию водной фазы, указанному в записях о синтезе."),
        ("Не путать первый короткий шаг на −50 мВ с последним: первый для утечки.", "Первый короткий импульс при −50 мВ использовали для оценки тока утечки; последний участок при −50 мВ — для регистрации хвостового тока."),
        ("На каждой концентрации брали отношение пика хвостового тока на соединении к пику в контроле с растворителем.", "Для каждой концентрации рассчитывали отношение пикового значения хвостового тока в присутствии соединения к соответствующему значению в контроле с растворителем."),
        ("Считали среднее и стандартную ошибку по концентрациям.", "Для каждого значения концентрации рассчитывали среднее значение и стандартную ошибку среднего."),
        ("После получения whole-cell держали мембрану на −80 мВ.", "После формирования whole-cell конфигурации потенциал удержания мембраны устанавливали на −80 мВ."),
    ]
    for old, new in replacements:
        value = value.replace(old, new)
    value = re.sub(r"(?i)по выгрузке\s*:", "По данным выгрузки результатов:", value)
    value = re.sub(r"(?i)ничего менять не надо\.?", "", value)
    value = re.sub(r"(?i)не в момент посева", "после периода прикрепления", value)
    value = re.sub(r"(?i)при\s+КТ\b", "при комнатной температуре", value)
    value = re.sub(r"(?i)до\s+КТ\b", "до комнатной температуры", value)
    value = re.sub(r"(?i)\bКТ\b", "комнатная температура", value)
    value = re.sub(r"(?i)при комнатной температуры|при комнатная температура", "при комнатной температуре", value)
    value = value.replace("при комнатной температуре (комнатной температуры)", "при комнатной температуре")
    for old, new in [
        ("ещё 0,6 мин держим 5%", "содержание водной фазы 5% поддерживали ещё 0,6 мин"),
        ("Кислота в обеих фазах, не только в воде.", "Обе подвижные фазы содержали муравьиную кислоту."),
        ("В Excel сводные параметры.", "Фармакокинетические параметры представлены в таблице."),
        ("Мозг брали на 4 ч, не на каждой точке.", "Образцы ткани головного мозга отбирали через 4 ч, а не в каждой временной точке."),
        ("По клеткам условия такие же, как при постановке теста.", "Указанные условия культивирования применяли при постановке теста."),
        ("Далее 30 мин при комнатной температуре, потом считывание", "Затем выдерживали 30 мин при комнатной температуре и регистрировали"),
        ("По данным выгрузки результатов:", "Обработка результатов:"),
        ("Референс тот же, ML-323.", "Референсный ингибитор — ML-323."),
        ("Получение соединение ", "Получение соединения "),
    ]:
        value = value.replace(old, new)
    # Remove editorial notes, not experimental facts.
    value = re.sub(r"(?im)^\s*(?:Внутренний код организаторов\s*:.*|ISM\d+)\s*$", "", value)
    value = re.sub(r"(?im)^\s*(?:По выгрузке|По данным выгрузки результатов)\s*:\s*$", "", value)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in value.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _clean_description(text: str, bundle: dict, language: str) -> str:
    """Remove pipeline commentary from the patent description and formalise notes."""
    blocks = []
    for block in re.split(r"\n\s*\n", str(text or "")):
        stripped = block.strip()
        if not stripped:
            continue
        first = stripped.splitlines()[0].strip().lower()
        internal_prefixes = (
            "кандидаты формулы маркуша", "ниже приведены структурные кандидаты",
            "узкая формула покрывает", "широкая формула не построена",
            "широкая формула проверена", "в исходном наборе идентифицировано",
            "патентная нумерация присвоена", "внутренние коды организаторов",
        )
        if any(first.startswith(prefix) for prefix in internal_prefixes):
            continue
        if "внутренние коды организаторов" in stripped.lower():
            continue
        stripped = re.sub(r"(?i)\s*Точные значения IC50[^.]*в соответствии с указаниями руководителя проекта\.?", "", stripped)
        cleaned = _formalize_procedure(stripped, bundle)
        if cleaned:
            blocks.append(cleaned)
    return "\n\n".join(blocks)


def _examples(bundle: dict, synthesis_organization: dict, language: str) -> str:
    data = bundle.get("scientific_data", {})
    syntheses = {item.get("compound_id"): item for item in data.get("syntheses", [])}
    chars = {}
    results = {}
    for item in data.get("characterizations", []):
        chars.setdefault(item.get("compound_id"), []).append(item)
    for item in data.get("results", []):
        results.setdefault(item.get("compound_id"), []).append(item)
    per_compound = synthesis_organization.get("per_compound", {})
    method_labels = {
        item.get("id"): (item.get("display_id") or f"Общая методика {index}")
        for index, item in enumerate(synthesis_organization.get("common_methods", []), start=1)
    }
    blocks = []
    for compound in data.get("compounds", []):
        patent, _lab = patent_and_lab(compound)
        cid = compound["id"]
        if language == "en":
            lines = [f"Example {patent}. Compound {patent}.", f"The structural formula of compound {patent} is shown with this example."]
        else:
            lines = [f"Пример {patent}. Соединение {patent}.", ""]

        synthesis = syntheses.get(cid)
        # Names are reported by the synthetic chemist, not generated by RDKit.
        # Use only the explicitly linked procedure (no mass-based reassignment).
        if synthesis and language == "ru":
            match = re.search(r"(?m)^Название:[ \t]*([^\n]+)", synthesis.get("procedure") or "")
            if match:
                name = _public_sanitize(match.group(1).strip(), bundle)
                lines[0] = f"Пример {patent}. {name}"
        organisation = per_compound.get(cid)
        if synthesis and organisation:
            preamble = _formalize_procedure(organisation.get("preamble") or "", bundle)
            if preamble:
                preamble = re.sub(r"(?im)^\s*(?:соединение\s+\d+|Название:[^\n]*)\s*$", "", preamble).strip()
                if preamble:
                    lines.append(preamble)
            if organisation.get("stages"):
                for stage in organisation["stages"]:
                    if stage.get("method_id"):
                        heading = str(stage.get("heading") or "")
                        title = re.sub(r"^Стадия\s+\d+\.\s*", "", heading).strip()
                        label = method_labels.get(stage["method_id"], "общей методике")
                        lines.append(f"Стадия {stage['stage_number']}. {title}. Подробное описание приведено в разделе «{label}».")
                    elif stage.get("text"):
                        lines.append(_formalize_procedure(stage["text"], bundle))
            elif organisation.get("whole_procedure"):
                lines.append(_formalize_procedure(organisation["whole_procedure"], bundle))
            elif synthesis.get("procedure") and not organisation.get("stages"):
                lines.append(_formalize_procedure(synthesis["procedure"], bundle))
        elif synthesis and synthesis.get("procedure"):
            lines.append(_formalize_procedure(synthesis["procedure"], bundle))
        else:
            lines.append("Для данного соединения приведена только структурная формула; экспериментальное получение не описано.")

        for item in chars.get(cid, []):
            value = _formalize_procedure(item.get("reported_result") or "", bundle)
            if value:
                method = item.get("method") or "метод не указан"
                lines.append(f"Аналитическая характеристика ({method}): {value}.")
        lines.extend(_public_result_lines(results.get(cid, []), language))
        blocks.append("\n\n".join(line for line in lines if line))
    return "\n\n".join(blocks)


def enrich_draft(draft: dict, bundle: dict, markush_slots: list[dict], synthesis_organization: dict,
                 claims_generated: dict, claims_validation: dict, language: str = "ru") -> dict:
    updated = dict(draft)
    updated["summary"] = _summary(bundle, markush_slots, language)
    updated["examples"] = _examples(bundle, synthesis_organization, language)
    updated["technical_field"] = _clean_description(updated.get("technical_field", ""), bundle, language)
    updated["background"] = _clean_description(updated.get("background", ""), bundle, language)
    updated["technical_problem"] = _clean_description(updated.get("technical_problem", ""), bundle, language)
    updated["technical_result"] = _clean_description(updated.get("technical_result", ""), bundle, language)
    updated["abstract"] = _clean_description(updated.get("abstract", ""), bundle, language)
    updated["drawings_description"] = _clean_description(updated.get("drawings_description", ""), bundle, language)
    updated["detailed_description"] = _clean_description(updated.get("detailed_description", ""), bundle, language)
    common_methods = []
    for index, method in enumerate(synthesis_organization.get("common_methods", []), start=1):
        display = f"Общая методика {index}" if language == "ru" else f"Common procedure {index}"
        common_methods.append({
            **method,
            "display_id": display,
            "text": _formalize_procedure(method.get("text") or "", bundle),
        })
    updated["common_methods"] = common_methods
    updated["synthesis_organization_statistics"] = synthesis_organization.get("statistics", {})
    updated["claim_candidates"] = claim_text_for_docx(claims_generated, claims_validation)
    updated["variable_descriptions"] = claims_generated.get("variable_descriptions", {})
    updated["claims_validation_status"] = claims_validation.get("status")
    if language == "ru":
        if updated["claim_candidates"]:
            updated["claims"] = (
                "Сформированы проекты независимых и зависимых структурных пунктов, а также отдельные предложения "
                "по композиции и применению, если соответствующие положения прямо раскрыты в проектных материалах. "
                "Все пункты требуют экспертной проверки раскрытия, объёма охраны, единства, правовой формы и согласованности "
                "с описанием. Автоматическая проверка не является заключением о патентоспособности или готовности к подаче. "
                "Статус проверки: " + str(claims_validation.get("status")) + "."
            )
        else:
            updated["claims"] = "Проекты пунктов формулы не сформированы: отсутствует подходящая валидированная структурная модель."
    else:
        updated["claims"] = "Claims generation is not enabled for the English-language/RU-jurisdiction profile in this release."

    if not bundle.get("selected_markush_id"):
        updated["claims_status"] = "BLOCKED"
    else:
        updated["claims_status"] = claims_validation.get("status", "REVIEW_REQUIRED")
    if language == "ru":
        updated["application_title"] = "Низкомолекулярные соединения, исследованные в качестве ингибиторов USP1"
        updated["technical_field"] = "Изобретение относится к медицинской химии, в частности к низкомолекулярным соединениям, исследованным в качестве ингибиторов убиквитин-специфической протеазы USP1."
        if updated["technical_problem"] == "Получение низкомолекулярных ингибиторов USP1, а также фармацевтических композиций и вариантов применения таких соединений.":
            updated["technical_problem"] = "Получение низкомолекулярных соединений, обладающих ингибирующей активностью в отношении USP1."
        updated["detailed_description"] = re.sub(r"(?m)^Техническая задача:.*\n?", "", updated["detailed_description"])
        updated["detailed_description"] = re.sub(r"(?m)^Технический результат, подтверждаемый представленными материалами:.*\n?", "", updated["detailed_description"])
        updated["background"] = updated["background"].replace("Настоящий черновик основан на собственных экспериментальных записях проекта; параметры цитируемого патента приведены только как уровень техники и не используются для восполнения пробелов в лабораторных записях проекта.", "Приведённые сведения относятся к известному уровню техники.")
    updated["polished"] = False
    return updated
