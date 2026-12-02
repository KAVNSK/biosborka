# API и контракт

Командная строка и HTTP вызывают `patentbridge.pipeline.run`.

## Команда

```bash
python -m patentbridge.cli run --input inputs --output work/run1 --language ru --provider deepseek --model deepseek-chat
```

`--language` принимает `ru` или `en`. Это язык черновика. Бланк при обоих значениях остаётся русским: схема участника 5 требует `language = ru` и `jurisdiction = RU`.

`--provider` принимает `deepseek`, `openai`, `grok`, `claude`, `local`. Для `local` адрес задаётся переменной `PATENTBRIDGE_BASE_URL`.

Код выхода 0 означает, что валидатор молчит и в четырёх разделах нет числа вне бланка. Иначе код 1, причина лежит в `run_report.json`.

## HTTP

```bash
python -m uvicorn patentbridge.api:app --host 127.0.0.1 --port 8080
```

| Метод | Путь | Что делает |
| --- | --- | --- |
| GET | `/health` | Ответ `{"status": "ok"}` |
| POST | `/runs` | Запускает прогон и возвращает `run_id` и отчёт |
| GET | `/runs/{run_id}` | Тот же отчёт |
| GET | `/runs/{run_id}/bundle` | Файл бланка |
| GET | `/runs/{run_id}/docx` | Файл заявки |

Тело `POST /runs`:

```json
{
  "input_dir": "C:/Users/alexk/Desktop/biosborka/inputs",
  "output_dir": "C:/Users/alexk/Desktop/biosborka/work/api-run",
  "language": "ru",
  "provider": "deepseek",
  "model": "deepseek-chat"
}
```

`output_dir` должен быть пустым по части каталога CSPE. Повтор в ту же папку вернёт ошибку 400, пока её не очистят. Состояние хранится в памяти процесса: после перезапуска uvicorn старые `run_id` пропадают, файлы на диске остаются.

## Файлы прогона

| Файл | Смысл |
| --- | --- |
| `bundle.json` | Бланк участника 5 |
| `findings.json` | Находки 15 правил участника 4 в их исходном виде |
| `markush_slots.json` | Три слота формулы |
| `draft.json` | Technical Field, Background, Summary, Detailed Description, Examples, Claims и научный комментарий |
| `application.docx` | Те же разделы, таблица и рисунок |
| `figures/` | PNG узкой формулы и SVG, который отдал CSPE |
| `cspe/` | Полный вывод химического движка |
| `run_report.json` | Статус, ошибки валидатора, какие методики сжала модель |

`draft_polished: true` значит, что ответ модели на текст разделов принят. `model_procedures` — номера соединений, у которых сжатая методика прошла проверку чисел. Если модель добавила число, в отчёте этого номера нет и в бланке остаётся текст записки.

## Контракт бланка

Схема: `vendor/prompts/PatentBridge_Prompts_v0.2/schemas/prompt_input_contract_v0.2.0.json`. Проверка: `validate_bundle` из того же пакета. Она смотрит и схему, и перекрёстные ссылки: источник доказательства существует, соединение и методика существуют, кандидат в неразрешённой связи указывает на известный объект.

Корень бланка:

| Поле | В этом прогоне |
| --- | --- |
| `project_id`, `generation_id` | `USP1`, `USP1-RUN` |
| `jurisdiction`, `language`, `generation_mode` | `RU`, `ru`, `FULL` |
| `assistance_mode` | `ASSISTED` |
| `selected_markush_id` | `null`, пока человек не выбрал формулу |
| `markush_handoff` | `null`. Схема принимает объект только со статусом `APPROVED` и `selected_by_user: true` |
| `scientific_data` | Соединения, доказательства, методики, анализы, результаты, узкий Маркуш со статусом `DRAFT` |
| `unresolved_relationships` | Конфликт массы или числа IC50 |
| `validation_feedback` | Те же находки, переложенные в формат issue: `issue_id`, `severity`, `status`, `description`, `required_action` |
| `task_context.output_pair` | `PATENT_DRAFT` и `SCIENTIFIC_REVIEW` |
| `run_metadata.prompt_pack_version` | `0.2.0` |

Внутри `scientific_data` у каждого соединения id вида `C1`…`C15` и `original_ids` с патентным номером. Результат указывает на соединение и на одну из методик: `usp1_enzymatic` или `cell_proliferation`. Если измерения нет, `availability` равен `NOT_TESTED`, а значение пустое.

Узкая формула в этом комплекте покрывает соединения 10, 11 и 15. Кластер из двенадцати молекул CSPE оставил без валидной формулы. Это честный статус `PARTIAL`, а не ошибка сборки бланка.
