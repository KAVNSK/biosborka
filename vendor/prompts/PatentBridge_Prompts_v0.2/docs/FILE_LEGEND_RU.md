# Легенда файлов PatentBridge Prompts v0.2

| Файл/папка | Назначение |
|---|---|
| `prompts/00_common_system.md` | Общие системные правила для всех задач |
| `prompts/01_patent_planning.md` | Preflight и планирование |
| `prompts/02_summary.md` | Генерация Summary |
| `prompts/03_detailed_description.md` | Генерация Detailed Description |
| `prompts/04_examples.md` | Генерация Synthetic, Characterization и Biological Examples |
| `prompts/05_claims.md` | Кандидатная формула изобретения и Claims Sidecar |
| `prompts/06_assertion_extraction.md` | Разбиение патентного текста на атомарные утверждения |
| `prompts/07_semantic_validation.md` | Смысловая проверка доказательности |
| `prompts/08_correction.md` | Локальная коррекция и feedback loop |
| `schemas/prompt_input_contract_v0.2.0.json` | Единый входной контракт |
| `schemas/prompt_output_schema_v0.2.0.json` | Единая выходная схема |
| `schemas/evidence_admissibility_policy_v0.2.json` | Правила допуска научных Evidence |
| `schemas/contract_binding_manifest.json` | Контроль неизменности схем и встроенных binding-копий |
| `schemas/scientific_schema_v0.1.0.json` | Исходная схема Scientific Data участника №3, без изменений |
| `schemas/claim_schema_v0.2.0.json` | Исходная схема Claims Sidecar участника №4, без изменений |
| `schemas/regulatory_rules_ru_v0.3.json` | Переданная нормативная матрица РФ |
| `schemas/section_requirements_ru_v0.3.json` | Матрица входных требований к четырём разделам |
| `schemas/scientific_evidence_rules_v0.1.json` | Исходные правила доказательности |
| `pipeline/generation_pipeline_v0.2.0.json` | Порядок задач и владельцы этапов |
| `pipeline/prompt_builder.py` | Сборка provider-neutral сообщений; API не вызывается |
| `pipeline/validate_bundle.py` | JSON Schema и cross-reference проверка входа |
| `pipeline/evidence_gate.py` | Предварительная классификация Evidence |
| `examples/sample_input_bundle_SYNTHETIC_v0.2.json` | Пустой синтетический вход для smoke-test |
| `examples/planning_result_shape_example.json` | Пример формы planning_result, не проектные данные |
| `testing/behavior_test_cases_v0.2.csv` | 25 сценариев ожидаемого поведения |
| `testing/validate_pack.py` | Статический тест комплекта и Prompt Builder |
| `testing/TEST_REPORT_RU.md` | Результаты и ограничения проверки |
| `docs/INTERFACE_REGISTER_RU.md` | Что согласовать с участниками №1, №3, №4 и разработчиками |
| `docs/IMPLEMENTATION_HANDOFF_RU.md` | Инструкция для интеграции |
| `docs/DECISION_LOG_RU.md` | Зафиксированные решения пользователя |
| `PatentBridge_Prompts_Summary_RU_v0.2.docx` | Саммари для команды |
| `PatentBridge_Developer_Handoff_RU_v0.2.docx` | Отдельная техническая передача разработчикам |
| `PatentBridge_Interface_Register_RU_v0.2.docx` | Отдельный документ с вопросами для согласования с командой |
