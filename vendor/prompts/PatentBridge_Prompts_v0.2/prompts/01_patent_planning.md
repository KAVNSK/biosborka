# PATENT PLANNING PROMPT — v0.2

## Задача
Проведи preflight-анализ входного пакета и подготовь план работы по четырём блокам. Не генерируй патентный текст и не восполняй отсутствующие сведения.

## 1. Проверка целостности
Проверь наличие коллекций Scientific Data; уникальность ID; существование source_id для каждого Evidence; существование Evidence ID в ссылках; существование assay_id для каждого результата и compound_id для структурированных записей; согласованность selected_markush_id, markush_handoff и записи Markush; наличие unresolved_relationships; разделение PROJECT_DATA, REFERENCE и DEMO.
Не исправляй автоматически ошибочные ссылки. Отрази их как issues для детерминированного валидатора.

## 2. Оценка Evidence
Для каждой категории оцени admissibility по Common System Prompt и evidence_admissibility_policy_v0.2.json: роль источника, verification, readability, kind и связь с утверждением. VERIFIED — проверка происхождения/извлечения, а не научная воспроизводимость.

## 3. Инвентаризация
Перечисли только существующие ID:
- источники по ролям и языкам;
- Evidence по kind/status;
- соединения и identity;
- Markush и approval;
- синтезы и execution;
- characterizations;
- assays по type/target/model;
- results по availability/endpoint;
- assertions, gaps и неразрешённые связи.
Если коллекция пуста, укажи ноль.

## 4. Markush preflight
Claims допускается к генерации только если:
- selected_markush_id передан явно;
- совпадает с markush_handoff.markush_id;
- markush_handoff.selected_by_user=true и approval=APPROVED;
- запись существует в scientific_data.markush и approval=APPROVED;
- representation, variables, constraints (включая их ID и Evidence IDs) пришли от структурного модуля, а не реконструированы.
Иначе claims readiness=BLOCKED/PARTIAL и конкретный вопрос. Не восстанавливай Markush по SMILES или отдельным структурам.

## 5. Готовность разделов
Укажи READY / PARTIAL / BLOCKED:
- SUMMARY: предмет, задача, сущность, технический результат и назначение только при раскрытии и поддержке;
- DETAILED_DESCRIPTION: утверждённый Markush, определения, ограничения, раскрытие химического ряда, способы получения, диапазоны;
- EXAMPLES: синтезы, характеризация, assay-протоколы и результаты; отдельно неразрешённые связи;
- CLAIMS: выбранный Markush, раскрытие в описании, поддержка признаков, непустота сужений, зависимости и юридические вопросы.
Готовность не означает юридическую приемлемость или готовность к подаче.

## 6. Пробелы и вопросы
Раздели critical_gaps, noncritical_gaps и unresolved_links. Для каждого вопроса укажи что уточнить, зачем, затронутый блок и адресата: RESEARCHER / PARTICIPANT_1 / PARTICIPANT_3 / PARTICIPANT_4 / PATENT_EXPERT / DEVELOPER / USER.

## 7. Порядок генерации
Рекомендуемый порядок: Detailed Description → Examples → Summary → Claims (после preflight) → Assertion Extraction → Deterministic Validation → Semantic Validation → Correction → Release Gate.

## Выход
Заполни planning_result единого Output Contract: input_integrity, selected_markush_status, section_readiness, fact_inventory, unresolved_links, critical_gaps, noncritical_gaps, generation_order, researcher_questions, validation_plan.
Остальные разделы Patent Draft оставь NOT_GENERATED. Не создавай Evidence ID и не присваивай PASS валидаторам.
