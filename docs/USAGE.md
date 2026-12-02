# Инструкция

## Подготовка

Нужен Python 3.10 или новее. На этой машине проверено на Python 3.14.

```bash
python -m pip install -r requirements.txt
```

Скопируйте `.env.example` в `.env` и впишите ключ:

```text
DEEPSEEK_API_KEY=ваш_ключ
```

Файл `.env` уже заполнен локально и стоит в `.gitignore`. В репозиторий он не входит. Если переменная с тем же именем уже задана в системе, она важнее файла.

## Обычный прогон

Положите в одну папку четыре файла или используйте готовую `inputs/`:

- SDF со свойствами `Compound_No` и IC50. В комплекте это `ISM_mols_with_activity (2).sdf`.
- Excel с той же таблицей.
- Записка биолога. В имени файла должно быть «биолог».
- Записка синтетика. В имени файла должно быть «синтет».

```bash
python -m patentbridge.cli run --input inputs --output work/run1 --language ru
```

Откройте `work/run1/application.docx` и `work/run1/run_report.json`. Пока `claims_status` равен `BLOCKED`, пункт формулы не готов к подаче: узкий Маркуш посчитан, но человек его не утвердил. Уровень техники берётся из `materials/prior_art`. Живое распознавание картинок включается копированием `ocsr.json.example` в `ocsr.json` и подстановкой существующих путей. Пока файла нет, картинки только извлекаются, а граф остаётся из SDF.

Английский черновик:

```bash
python -m patentbridge.cli run --input inputs --output work/run-en --language en
```

Повторный запуск в ту же папку остановится, потому что каталог CSPE уже не пуст. Укажите новую папку или удалите старую.

Прогон без модели, даже если ключ лежит в `.env`, из тестов делается пустым ключом в настройках. Из командной строки модель отключается, если убрать ключ из `.env` и из окружения.

## API

```bash
python -m uvicorn patentbridge.api:app --host 127.0.0.1 --port 8080
```

Создать прогон:

```bash
python -c "import urllib.request, json; body=json.dumps({'input_dir':'inputs','output_dir':'work/api-run','language':'ru'}).encode(); req=urllib.request.Request('http://127.0.0.1:8080/runs', data=body, headers={'Content-Type':'application/json'}); print(urllib.request.urlopen(req).read().decode())"
```

Дальше `GET /runs/{run_id}/bundle` и `GET /runs/{run_id}/docx`. Описание полей — в `docs/API.md`.

## Что передать на GitHub

В коммит входят код, `vendor/`, `inputs/`, `tests/`, `docs/`, `materials/` без PDF и этот `results/`. Не входят `.env`, `archive/`, `work/`, PDF и ZIP: они перечислены в `.gitignore`.

Закрытый репозиторий с этой машины не создавался: нет команды `git` и неизвестен адрес владельца. Перед первым пушем проверьте, что `.env` не попал в индекс.
