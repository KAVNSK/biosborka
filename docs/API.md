# CLI и HTTP

CLI и HTTP запускают `patentbridge.pipeline.run`.

```powershell
python -m patentbridge run --input inputs --output work/run1 --adaptive-markush --offline
python -m uvicorn patentbridge.api:app --host 127.0.0.1 --port 8080
```

`--formula <ID>` выбирает русского семейного кандидата. `--accept-formula` подтверждает модель отдельным действием. Для английского пункта передайте `--language en`. Если единой узкой схемы нет, английский пункт получит статус `BLOCKED`. Поисковый отчёт передаётся через `--prior-art-results <JSON>`. [Поиск и импорт](PCT_AND_SEARCH.md).

## Маршруты

- `GET /` — пять экранов пользователя. `GET /health` — проверка сервиса.
- `POST /ui/runs` — multipart: `sdf`, `xlsx`, `bio`, `synth`, настройки и дополнительные файлы. `prior_art_results` — необязательный JSON результатов поиска.
- `POST /ui/runs/{run_id}/image` — JSON с `number` и `smiles` для подтверждения картинки без графа. Выполняется перерасчёт.
- `POST /ui/runs/{run_id}/formula` — JSON с `markush_id` и необязательным `approve` для русской формулы. Документ пересобирается без нового расчёта химии.
- `GET /ui/runs/{run_id}/docx` — заявление в DOCX. `GET /ui/runs/{run_id}/artifact/{name}` — разрешённые отчёты и рисунки.
- `POST /runs` — JSON с `input_dir`, `output_dir` и необязательными `language`, `provider`, `model`, `adaptive_markush`, `scheme_path`, `ocsr_path`, `markush_id`, `approve_markush` и `prior_art_results_path`. `GET /runs/{run_id}` — отчёт. `GET /runs/{run_id}/bundle` и `GET /runs/{run_id}/docx` — результаты.

Файловый API предназначен для локального запуска. Выходная папка должна быть новой. Отчёт `run_report.json` разделяет технический статус `status`, статус пункта `claims_status` и разрешение выпуска `claims_export_ready`.

## Контракты результата

- `bundle.json` хранит связанные соединения, измерения, методики, свидетельства и нерешённые связи. Контракт: `vendor/prompts/PatentBridge_Prompts_v0.2/schemas/prompt_input_contract_v0.2.0.json`.
- `markush_slots.json` хранит семейные модели. `unified_*.json` и соответствующие PNG содержат единые схемы и допустимые сочетания.
- `pct_claims.json` хранит английские структурные пункты, связанные предложения, разрешённые сочетания и свидетельства. `claims_validation.json` хранит результат проверки активного профиля.
- `prior_art_audit.json` хранит импортированные публикации, кандидатов для проверки по пунктам и рекомендации по публичным выдержкам. Модель не принимает решение о новизне.
