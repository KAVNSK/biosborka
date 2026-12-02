# PatentBridge

Из структур, таблицы активностей и двух лабораторных записок собирается черновик заявки. Химию считает RDKit. Числа из записки попадают в текст только если они уже есть в исходных файлах. Экран в эту версию не входит.

## Запуск

```bash
python -m pip install -r requirements.txt
python -m patentbridge.cli run --input inputs --output work/run1 --language ru
```

Папка `work/run1` должна быть новой. Ключ модели лежит в `.env` и в GitHub не попадает. Проверка без модели:

```bash
python -m unittest discover -s tests -v
```

HTTP для второго участника: `python -m uvicorn patentbridge.api:app --host 127.0.0.1 --port 8080`.

## Папки

| Папка | Что там |
| --- | --- |
| `patentbridge/` | Код прогона |
| `inputs/` | Файлы организаторов: SDF, Excel, две записки |
| `tests/fixtures/stress/` | Отдельный синтетический набор |
| `vendor/` | CSPE, правила и схема бланка |
| `docs/` | Как это устроено и как запускать |
| `results/deepseek/` | Ранний прогон с моделью. Папку не перезаписывать |
| `results/stress/` | Последний прогон синтетического набора без модели |
| `materials/` | ТЗ и карточки уровня техники. PDF в GitHub не входят |
| `work/`, `archive/` | Черновики и архивы. В GitHub не входят |

Дальше: [инструкция](docs/USER.md), [как пользоваться](docs/USAGE.md), [как устроено](docs/ARCHITECTURE.md), [синтетический набор](docs/STRESS.md).
