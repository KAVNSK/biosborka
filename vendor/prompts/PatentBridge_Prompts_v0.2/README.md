# PatentBridge Prompts v0.2.0

Промпт-комплект участника №5 для генерации научно-патентного черновика по профилю РФ.

## Включено
- общий system prompt и четыре генератора разделов;
- planning, assertion extraction, semantic validation и correction prompts;
- единый Input Contract и Output Schema;
- Evidence admissibility policy;
- неизменённые схемы Scientific Data и Claims;
- pipeline, prompt builder, input validator;
- staging contract для неразрешённых связей;
- 25 поведенческих сценариев;
- техническая передача и реестр интерфейсов.

## Важно
Схемы `scientific_schema_v0.1.0.json` и `claim_schema_v0.2.0.json` скопированы из v0.1 без изменений. Их точные структурные копии встроены в Input/Output Contract и сверяются тестом; исходные файлы не менялись. Новые `markush_handoff` и `unresolved_relationships` — адаптерные поля входного контракта; их нужно согласовать с владельцами модулей №1, №3 и №4.

## Быстрый старт
```bash
pip install -r requirements.txt
python testing/validate_pack.py
python pipeline/validate_bundle.py --input examples/sample_input_bundle_SYNTHETIC_v0.2.json
python pipeline/evidence_gate.py --input examples/sample_input_bundle_SYNTHETIC_v0.2.json
python pipeline/prompt_builder.py --task planning --input examples/sample_input_bundle_SYNTHETIC_v0.2.json --out messages.json --validate
```

Prompt Builder только формирует messages JSON. Он не вызывает LLM API. См. `testing/TEST_REPORT_RU.md`.

## Документы для команды
- `PatentBridge_Prompts_Summary_RU_v0.2.docx` — общее саммари.
- `PatentBridge_Developer_Handoff_RU_v0.2.docx` — инструкция разработчикам.
- `PatentBridge_Interface_Register_RU_v0.2.docx` — вопросы для согласования с участниками.
