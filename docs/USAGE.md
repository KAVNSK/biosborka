# Шпаргалка

Полная инструкция: [USER.md](USER.md).

```bash
python -m pip install -r requirements.txt
python -m uvicorn patentbridge.api:app --host 127.0.0.1 --port 8080
```

Страница открывается на `http://127.0.0.1:8080/`. Четыре файла выбираются кнопками, папку результата называть не нужно.

Та же сборка из командной строки:

```bash
python -m patentbridge run --input inputs --output work/run1
```

Ключ модели, если он нужен: `DEEPSEEK_API_KEY` в `.env`. Без ключа текст берётся из файлов.

В папке исходников четыре файла рядом: SDF с `Compound_No`, Excel с IC50, записка со словом «биолог» и записка со словом «синтет».

Откройте `work/run1/application.docx`. Статус русского пункта виден в отчёте. Если семейный кандидат один, его можно подтвердить командой:

```bash
python -m patentbridge run --input inputs --output work/run2 --accept-formula
```

Если формул несколько, номер берётся из `markush_slots.json`:

```bash
python -m patentbridge run --input inputs --output work/run2 --formula M-F002
```

Свои границы IC50: `--scheme моя_схема.json`. Для английских структурных пунктов и перевода методик укажите `--language en` и настройте ключ модели. Полный отчёт: `--json`. Поиск и импорт публикаций описаны в [PCT_AND_SEARCH.md](PCT_AND_SEARCH.md).

Папка результата должна быть новой и не лежать внутри исходников. Повтор в ту же папку останавливается до расчёта химии.

Старые имена флагов `--approve-markush` и `--markush-id` тоже работают.

HTTP: `python -m uvicorn patentbridge.api:app --host 127.0.0.1 --port 8080`. Поля в [API.md](API.md).
