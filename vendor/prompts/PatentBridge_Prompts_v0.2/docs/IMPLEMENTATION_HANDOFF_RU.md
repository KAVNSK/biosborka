# PatentBridge Prompts v0.2 — техническая передача разработчикам

## 1. Область реализации
Prompt layer участника №5 для генерации четырёх разделов патентного черновика на русском языке по профилю РФ, Scientific Review, Assertion Register и Claims Sidecar.

## 2. Неизменяемые схемы
Схемы `scientific_schema_v0.1.0.json` (участник №3) и `claim_schema_v0.2.0.json` (участник №4) скопированы без изменений. Их SHA-256 записаны в `schemas/contract_binding_manifest.json`. Чтобы JSON Schema работали без внешнего URL-resolver, точные структурные копии встроены в Input/Output Contract с локальными `$ref` и nested `$id`; тест проверяет совпадение встроенной копии с исходным файлом. Нормативная матрица RU v0.3 и section requirements v0.3 также сохранены без изменений.

## 3. Единый вход
Приложение формирует объект по `prompt_input_contract_v0.2.0.json`.
До LLM-вызова приложение:
1. валидирует JSON Schema;
2. валидирует межсущностные ссылки;
3. проверяет selected Markush/handoff;
4. вычисляет Evidence admissibility;
5. добавляет application-owned run_metadata.

`unresolved_relationships` — staging-механизм для исходных записей, чья связь с Compound ID/Assay ID не подтверждена. Это не новая версия Scientific Data Schema и не запись, которую можно автоматически преобразовать в synthesis/result. `markush_handoff.constraints` передаёт ограничения из структурного модуля; если machine_expression отсутствует/не поддерживается, subset/constraint checks остаются UNKNOWN.

## 4. Единый выход
Каждый prompt возвращает `prompt_output_schema_v0.2.0.json`.
- Patent Draft — чистый текст.
- Scientific Review — доказательства, локаторы, пробелы, конфликты и вопросы.
- Claims Sidecar — только для Claims; отдельно валидируется по Claim Schema.
- Assertion Register — атомарные утверждения.
- Planning/Correction/Validation summaries — поля единого envelope.

## 5. Разделение ответственности
LLM формирует черновой текст, атомизирует утверждения, объясняет смысловую поддержку/пробелы и предлагает локальные исправления.
Приложение/детерминированные валидаторы проверяют JSON Schema и ссылки, точные значения/единицы/идентификаторы, граф зависимостей, Markush subset/nonempty, версии и хэши.
Эксперт подтверждает научную достаточность, применимость обобщений, юридическую форму, единство и достаточность раскрытия; INTERPRETATION подтверждается до включения в Patent Draft.

## 6. Два документа
Patent Draft и Scientific Review создаются из одного project_id, generation_id и input snapshot. Evidence IDs и внутренние комментарии не попадают в Patent Draft. После изменения текста связанные проверки/аттестации инвалидируются.

## 7. Порядок запуска
1. Input validation.
2. Cross-reference / Evidence gate.
3. Planning.
4. Detailed Description.
5. Examples.
6. Summary.
7. Claims — только после hard gate.
8. Assertion Extraction.
9. Deterministic Validation.
10. Semantic Validation.
11. Conditional Correction.
12. Release Gate.

## 8. Retry
Лимит попыток, retry_after и расписание задаёт приложение. LLM не создаёт timestamp и не запускает таймер. Повтор разрешён только при изменении входа/версии/экспертного ответа. BLOCK не снимается истечением времени.

## 9. Локальный запуск
```bash
pip install -r requirements.txt
python testing/validate_pack.py
python pipeline/validate_bundle.py --input examples/sample_input_bundle_SYNTHETIC_v0.2.json
python pipeline/prompt_builder.py --task planning --input examples/sample_input_bundle_SYNTHETIC_v0.2.json --out messages.json --validate
```
Prompt Builder только формирует messages JSON; он не вызывает LLM API.
