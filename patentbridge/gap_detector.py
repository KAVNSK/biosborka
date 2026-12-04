"""Evidence-grounded scientific gap and consistency checks for the project bundle."""

from __future__ import annotations

from collections import defaultdict
import re


_CONCENTRATION_TO_NM = {"M": 1e9, "mM": 1e6, "uM": 1e3, "µM": 1e3, "μM": 1e3, "nM": 1.0, "pM": 1e-3}
_VALID_RELATIONS = {"=", "<", ">", "<=", ">=", "≤", "≥"}


def _add(rows, rule_id, severity, object_id, detail, recommendation, evidence_ids=None):
    rows.append({
        "id": f"GAP-{len(rows) + 1:04d}",
        "rule_id": rule_id,
        "severity": severity,
        "object": object_id,
        "detail": detail,
        "recommendation": recommendation,
        "evidence_ids": list(evidence_ids or []),
        "source": "PatentBridge v2.2 deterministic rule",
    })


def _value_nm(row):
    value = row.get("value")
    unit = row.get("unit")
    if value is None or unit not in _CONCENTRATION_TO_NM:
        return None
    return float(value) * _CONCENTRATION_TO_NM[unit]


def detect_scientific_gaps(bundle: dict, upstream_findings: list[dict] | None = None) -> dict:
    data = bundle.get("scientific_data", {})
    rows: list[dict] = []
    evidence = {item.get("id"): item for item in data.get("evidence", [])}
    source_ids = {item.get("id") for item in data.get("sources", [])}
    compounds = {item.get("id"): item for item in data.get("compounds", [])}
    assays = {item.get("id"): item for item in data.get("assays", [])}
    syntheses = defaultdict(list)
    characterizations = defaultdict(list)
    for item in data.get("syntheses", []):
        syntheses[item.get("compound_id")].append(item)
    for item in data.get("characterizations", []):
        characterizations[item.get("compound_id")].append(item)

    for item in bundle.get("unresolved_relationships", []) or []:
        _add(rows, "RELATIONSHIP_UNRESOLVED", "REVIEW", item.get("id") or item.get("locator") or "relationship",
             item.get("question") or "Связь между исходной записью и объектом не разрешена.",
             "Сверить исходный файл и подтвердить связь с конкретным соединением или измерением.", item.get("evidence_ids"))

    for assay_id, assay in assays.items():
        procedure = str(assay.get("procedure") or "")
        if not procedure.strip():
            _add(rows, "ASSAY_PROTOCOL_MISSING", "REVIEW", assay_id,
                 "Для методики отсутствует описание процедуры.",
                 "Добавить протокол из первичной лабораторной записи; не подставлять методику из уровня техники.", assay.get("evidence_ids"))
        if assay.get("replicates") is None:
            detail = "Количество и тип биологических/технических повторов не указаны."
            recommendation = "Уточнить число независимых экспериментов и технических повторов."
            if assay_id == "lcms_characterization":
                detail = "Количество повторных аналитических измерений не указано."
                recommendation = "Уточнить число повторных инъекций или измерений, если применимо."
            elif assay_id == "pk_oral_rat":
                match = re.search(r"(?:по|кажд[а-я]+)\s+(\d+)\s+самц[а-я]*\s+крыс", procedure, re.I)
                detail = (f"Указано {match.group(1)} животных на группу; независимые повторы исследования не описаны." if match else "Размер групп и независимые повторы требуют уточнения.")
                recommendation = "Разграничить число животных, независимые исследования и повторные аналитические измерения."
            _add(rows, "ASSAY_REPLICATES_UNREPORTED", "WARN", assay_id, detail, recommendation, assay.get("evidence_ids"))
        if not assay.get("model") or not assay.get("target"):
            _add(rows, "ASSAY_MODEL_OR_TARGET_MISSING", "REVIEW", assay_id,
                 "Не полностью определены модель или биологическая мишень.",
                 "Уточнить модель, мишень и используемую систему измерения.", assay.get("evidence_ids"))
        if assay_id == "cell_proliferation" and "MDA-MB-436" in procedure and "L-15" in procedure and "5% CO2" in procedure.replace("₂", "2"):
            _add(rows, "CELL_CULTURE_CONDITION_REVIEW", "REVIEW", assay_id,
                 "В исходной записи одновременно указаны среда Leibovitz L-15 и атмосфера с 5% CO₂; сочетание требует проверки по паспорту клеточной линии и фактическому журналу культивирования.",
                 "Подтвердить реальные условия инкубации и рекомендации поставщика клеток. Не исправлять запись автоматически.", assay.get("evidence_ids"))

    grouped_results = defaultdict(list)
    for result in data.get("results", []) or []:
        rid = result.get("id")
        cid = result.get("compound_id")
        assay_id = result.get("assay_id")
        grouped_results[(cid, assay_id, result.get("endpoint"))].append(result)
        if cid not in compounds:
            _add(rows, "RESULT_COMPOUND_LINK_INVALID", "BLOCK", rid,
                 f"Результат ссылается на неизвестное соединение {cid}.",
                 "Исправить связь результата с идентификатором соединения.", result.get("evidence_ids"))
        if assay_id not in assays:
            _add(rows, "RESULT_ASSAY_LINK_INVALID", "BLOCK", rid,
                 f"Результат ссылается на неизвестную методику {assay_id}.",
                 "Исправить связь результата с идентификатором методики.", result.get("evidence_ids"))
        if result.get("availability") == "PRESENT" and result.get("value") is None:
            _add(rows, "RESULT_PRESENT_WITHOUT_VALUE", "BLOCK", rid,
                 "Результат помечен как измеренный, но числовое значение отсутствует.",
                 "Проверить исходную таблицу; не считать пустую ячейку измерением.", result.get("evidence_ids"))
        if result.get("availability") != "PRESENT" and result.get("value") is not None:
            _add(rows, "RESULT_VALUE_STATUS_CONFLICT", "REVIEW", rid,
                 "Числовое значение присутствует, но статус результата не равен PRESENT.",
                 "Сверить статус с первичным источником.", result.get("evidence_ids"))
        if (result.get("availability") == "PRESENT" or result.get("value") is not None) and result.get("relation") not in _VALID_RELATIONS:
            _add(rows, "RESULT_RELATION_INVALID", "REVIEW", rid,
                 f"Не распознано отношение для значения: {result.get('relation')!r}.",
                 "Уточнить, является ли значение точным, верхней или нижней границей.", result.get("evidence_ids"))
        if result.get("endpoint") in {"IC50", "EC50", "Ki", "Kd"}:
            if result.get("value") is not None and float(result["value"]) <= 0:
                _add(rows, "RESULT_NONPOSITIVE_CONCENTRATION", "BLOCK", rid,
                     "Концентрационный показатель должен быть положительным.",
                     "Проверить исходную запись и единицы измерения.", result.get("evidence_ids"))
            if result.get("value") is not None and result.get("unit") not in _CONCENTRATION_TO_NM:
                _add(rows, "RESULT_CONCENTRATION_UNIT_UNKNOWN", "REVIEW", rid,
                     f"Единица концентрации не входит в поддерживаемый словарь: {result.get('unit')}.",
                     "Уточнить единицу и привести её к однозначному обозначению.", result.get("evidence_ids"))
        for evidence_id in result.get("evidence_ids") or []:
            if evidence_id not in evidence:
                _add(rows, "RESULT_EVIDENCE_LINK_INVALID", "BLOCK", rid,
                     f"Не найден источник доказательства {evidence_id}.",
                     "Восстановить ссылку на исходный документ и локатор.", [evidence_id])

    for key, group in grouped_results.items():
        if len(group) < 2:
            continue
        baseline = group[0]
        baseline_nm = _value_nm(baseline)
        for other in group[1:]:
            other_nm = _value_nm(other)
            if baseline_nm is None or other_nm is None:
                conflict = baseline.get("value") != other.get("value") or baseline.get("unit") != other.get("unit") or baseline.get("relation") != other.get("relation")
            else:
                conflict = abs(baseline_nm - other_nm) > max(1e-9, abs(baseline_nm) * 1e-6) or baseline.get("relation") != other.get("relation")
            if conflict:
                _add(rows, "DUPLICATE_MEASUREMENT_CONFLICT", "REVIEW", f"{key[0]}|{key[1]}|{key[2]}",
                     f"Для одной пары соединение/методика/endpoint найдены расходящиеся записи: {baseline.get('id')} и {other.get('id')}.",
                     "Сверить исходные листы, измерения и единицы; не выбирать значение автоматически.",
                     list(dict.fromkeys((baseline.get("evidence_ids") or []) + (other.get("evidence_ids") or []))))

    for cid, compound in compounds.items():
        if compound.get("identity") != "CONFIRMED":
            _add(rows, "COMPOUND_IDENTITY_UNCONFIRMED", "REVIEW", cid,
                 f"Структурная идентичность имеет статус {compound.get('identity')}.",
                 "Подтвердить структуру по исходному SDF/изображению и аналитическим данным.", compound.get("evidence_ids"))
        if not syntheses.get(cid):
            _add(rows, "SYNTHESIS_NOT_DOCUMENTED", "REVIEW", cid,
                 "Для соединения отсутствует отдельная запись о воспроизводимой методике синтеза.",
                 "Запросить первичную запись синтетика или явно оставить методику нераскрытой.", compound.get("evidence_ids"))
        if not characterizations.get(cid):
            _add(rows, "CHARACTERIZATION_NOT_LINKED", "WARN", cid,
                 "В bundle не привязана аналитическая характеристика к этому соединению.",
                 "Проверить наличие LC-MS, ЯМР или иных подтверждающих данных.", compound.get("evidence_ids"))

    for synthesis in data.get("syntheses", []) or []:
        if not str(synthesis.get("procedure") or "").strip():
            _add(rows, "SYNTHESIS_PROCEDURE_EMPTY", "REVIEW", synthesis.get("id"),
                 "Запись синтеза не содержит текста методики.",
                 "Получить первичную лабораторную запись; не генерировать реакционные стадии.", synthesis.get("evidence_ids"))
        if synthesis.get("execution") != "PERFORMED":
            _add(rows, "SYNTHESIS_EXECUTION_UNCONFIRMED", "REVIEW", synthesis.get("id"),
                 f"Статус выполнения синтеза: {synthesis.get('execution')}.",
                 "Подтвердить, что процедура действительно была выполнена.", synthesis.get("evidence_ids"))

    for item in data.get("evidence", []) or []:
        if item.get("source_id") not in source_ids:
            _add(rows, "EVIDENCE_SOURCE_LINK_INVALID", "BLOCK", item.get("id"),
                 f"Не найден источник {item.get('source_id')}.",
                 "Восстановить источник и локатор доказательства.", [item.get("id")])
        if item.get("readability") == "FAIL":
            _add(rows, "EVIDENCE_UNREADABLE", "BLOCK", item.get("id"),
                 "Источник помечен как нечитаемый.",
                 "Получить читаемую копию первичного документа.", [item.get("id")])
        elif item.get("verification") != "VERIFIED" or item.get("readability") != "PASS":
            _add(rows, "EVIDENCE_UNVERIFIED", "REVIEW", item.get("id"),
                 "Источник не прошёл полную проверку происхождения/читаемости.",
                 "Проверить запись по первичному документу.", [item.get("id")])

    severity_rank = {"BLOCK": 0, "REVIEW": 1, "WARN": 2, "INFO": 3}
    rows.sort(key=lambda item: (severity_rank.get(item["severity"], 9), item["rule_id"], item["object"]))
    for index, item in enumerate(rows, start=1):
        item["id"] = f"GAP-{index:04d}"
    counts = {level: sum(1 for item in rows if item["severity"] == level) for level in ("BLOCK", "REVIEW", "WARN", "INFO")}
    return {
        "version": "2.2.0",
        "status": "BLOCKED" if counts["BLOCK"] else "REVIEW_REQUIRED" if counts["REVIEW"] else "WARNINGS" if counts["WARN"] else "NO_FLAGGED_GAPS",
        "counts": counts,
        "findings": rows,
        "upstream_finding_count": len(upstream_findings or []),
        "limitations": [
            "Rules flag inconsistencies and missing disclosures; they do not establish scientific invalidity.",
            "The L-15/CO2 rule is a verification prompt, not an automatic correction or a conclusion about cell viability.",
            "No external literature or supplier protocol is fetched by this offline detector.",
        ],
    }
