"""Command line. The same run is available over HTTP."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from patentbridge.config import Settings
from patentbridge.pipeline import run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="patentbridge",
        description="Собрать черновик заявки из SDF, таблицы IC50 и двух записок.",
        epilog="Пример: patentbridge run --input inputs --output work/run1",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run", help="Собрать заявку в новую папку.")
    run_parser.add_argument("--input", "-i", required=True, type=Path, help="Папка с SDF, Excel и двумя записками.")
    run_parser.add_argument("--output", "-o", required=True, type=Path, help="Новая папка для заявки.")
    run_parser.add_argument("--language", choices=("ru", "en"), default="ru", help="Язык текста заявки. По умолчанию ru.")
    run_parser.add_argument("--scheme", type=Path, help="Свой файл границ IC50.")
    run_parser.add_argument(
        "--accept-formula",
        "--approve-markush",
        action="store_true",
        help="Открыть пункт формулы. Если узкая формула одна, берётся она.",
    )
    run_parser.add_argument(
        "--formula",
        "--markush-id",
        default=None,
        help="Какую узкую формулу открыть, например M-CLUSTER_002.",
    )
    run_parser.add_argument("--ocsr", type=Path, help="Свой файл распознавания картинок.")
    run_parser.add_argument("--provider", default="deepseek", help="Модель: deepseek, openai, grok, claude или local.")
    run_parser.add_argument("--model", default="deepseek-chat", help="Имя модели у выбранного провайдера.")
    run_parser.add_argument("--json", action="store_true", help="Напечатать полный отчёт, а не короткое резюме.")
    args = parser.parse_args(argv)
    settings = Settings(
        language=args.language,
        provider=args.provider,
        model=args.model,
        scheme_path=args.scheme,
        approve_markush=args.accept_formula,
        markush_id=args.formula,
        ocsr_path=args.ocsr,
    )
    try:
        report = run(args.input, args.output, settings)
    except (FileNotFoundError, FileExistsError, ValueError) as exc:
        print(str(exc))
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _summary(report)
    return 0 if report["status"] == "ok" else 1


def _summary(report: dict) -> None:
    claims = {"BLOCKED": "закрыт", "DRAFT": "черновик"}.get(report.get("claims_status"), report.get("claims_status"))
    print(f"Статус: {report.get('status')}")
    print(f"Соединений: {report.get('compounds')}")
    print(f"Узких формул: {report.get('selected_markush_models')}")
    print(f"Пункт формулы: {claims}")
    broad = (report.get("markush_slots") or {}).get("broad")
    if report.get("broad_structures"):
        print("Широкая формула: нарисована в разделе Markush")
    elif broad == "module_not_connected":
        print("Широкая формула: выключена, список классов пуст")
    if report.get("validation_errors"):
        print("Ошибки:")
        for item in report["validation_errors"]:
            print(f"- {item}")
    if report.get("unknown_numbers"):
        print("Чужие числа: " + ", ".join(report["unknown_numbers"]))
    print("Заявка: " + report["outputs"]["docx"])


if __name__ == "__main__":
    raise SystemExit(main())
