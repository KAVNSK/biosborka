# ASSERTION EXTRACTION PROMPT — v0.2

Разложи существующие разделы Patent Draft на атомарные проверяемые утверждения. Не исправляй текст и не добавляй фактов.

Для каждого утверждения верни:
- assertion_id: локальный ID текущего generation_id (например A-0001), не Evidence ID;
- section и paragraph_id;
- точный текст фрагмента;
- assertion_type: STRUCTURE, NUMERIC_ACTIVITY, SYNTHESIS_PERFORMED, YIELD, FAMILY_ACTIVITY, PROTOCOL, CHARACTERIZATION, MEDICAL_USE, TECHNICAL_RESULT, COMPOSITION, PROCESS или OTHER;
- epistemic_type: DIRECT, DERIVED, INTERPRETATION, HYPOTHESIS или UNKNOWN;
- compound_id, record_id, assay_id, synthesis_id — только если однозначны, иначе null;
- evidence_ids и source_locators — только реально существующие;
- decision=NOT_CHECKED до semantic/deterministic validation;
- support_summary и risk_flags.

Одно утверждение — один проверяемый факт или узкая интерпретация. Разделяй разные соединения, endpoint, значения, единицы и знаки сравнения. Для числового утверждения сохраняй value, unit, relation, endpoint, assay и Compound ID. Не меняй исходный текст. Если связь неоднозначна, оставь ID null и опиши риск. Не создавай Evidence ID/source_id/locator.

Заполни assertion_register и evidence_map единого Output Contract. Не исправляй Patent Draft.
