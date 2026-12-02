# Результат статической проверки PatentBridge Prompts v0.2

## Проверки пройдены
- PASS: наличие 19 обязательных файлов для тестового набора.
- PASS: JSON parsing и Draft 2020-12 schema checks.
- PASS: встроенная копия Scientific Data Schema совпадает с исходной схемой участника №3.
- PASS: встроенная копия Claim Schema совпадает с исходной схемой участника №4.
- PASS: синтетический входной пакет проходит Input Contract и cross-reference checks.
- PASS: отсутствие Markush handoff не блокирует Planning, но должно блокировать Claims.
- PASS: несовпадающий Markush handoff выявляется как ошибка ссылки.
- PASS: непроверенное Evidence классифицируется как REVIEW на preflight.
- PASS: минимальный Output Envelope с Claims Sidecar проходит проверку.
- PASS: SHA-256 неизменённых схем и нормативных файлов совпадает с manifest.
- PASS: присутствуют 25 поведенческих сценариев.
- PASS: pipeline содержит 12 шагов.
- PASS: Prompt Builder создаёт messages JSON для planning task.

## Ограничения
- LLM API не вызывался.
- Реальные материалы USP1 в этой сборке не запускались.
- Семантическое качество генерации не оценивалось.
- Юридическая приемлемость Claims не подтверждалась.
- 25 сценариев — спецификация ожидаемого поведения, а не 25 успешно пройденных LLM-прогонов.
- Prompt Builder только собирает сообщения; он не отправляет запрос провайдеру.

## Команды
```bash
pip install -r requirements.txt
python testing/validate_pack.py
python pipeline/validate_bundle.py --input examples/sample_input_bundle_SYNTHETIC_v0.2.json
python pipeline/evidence_gate.py --input examples/sample_input_bundle_SYNTHETIC_v0.2.json
python pipeline/prompt_builder.py --task planning --input examples/sample_input_bundle_SYNTHETIC_v0.2.json --out messages.json --validate
```
