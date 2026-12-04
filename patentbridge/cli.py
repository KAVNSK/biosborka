"""Command line. The same run is available over HTTP."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from patentbridge import __version__

from patentbridge.config import Settings
from patentbridge.pipeline import run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="patentbridge",
        description="Собрать черновик заявки из SDF, таблицы IC50 и двух записок.",
        epilog="Пример: patentbridge run --input inputs --output work/run1",
    )
    parser.add_argument("--version", action="version", version=f"PatentBridge {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    importer = sub.add_parser("prior-art-import", help="Импортировать выдачу патентного поиска.")
    importer.add_argument("--input", required=True, type=Path)
    importer.add_argument("--output", required=True, type=Path)
    importer.add_argument("--source", required=True)
    importer.add_argument("--query", required=True, help="Запрос или ссылка на ручной поиск.")
    importer.add_argument("--searched-on", required=True, help="Дата поиска, ГГГГ-ММ-ДД.")
    importer.add_argument("--cutoff", help="Контрольная дата для сортировки публикаций.")
    reviewer = sub.add_parser("prior-art-review", help="Предварительно разобрать публичные выдержки патентов.")
    reviewer.add_argument("--input", required=True, type=Path, help="JSON результатов импорта.")
    reviewer.add_argument("--output", required=True, type=Path)
    search = sub.add_parser("prior-art-search", help="Выполнить один текстовый запрос CQL в EPO OPS.")
    search.add_argument("--query", required=True, help="Публичные поисковые термины на CQL.")
    search.add_argument("--output", required=True, type=Path)
    search.add_argument("--limit", type=int, default=25)
    search.add_argument("--cutoff", help="Контрольная дата для сортировки публикаций.")
    run_parser = sub.add_parser("run", help="Собрать заявку в новую папку.")
    run_parser.add_argument("--input", "-i", required=True, type=Path, help="Папка с SDF, Excel и двумя записками.")
    run_parser.add_argument("--output", "-o", required=True, type=Path, help="Новая папка для заявки.")
    run_parser.add_argument("--language", choices=("ru", "en"), default="ru", help="Язык текста заявки. По умолчанию ru.")
    run_parser.add_argument("--scheme", type=Path, help="Свой файл границ IC50.")
    run_parser.add_argument(
        "--accept-formula",
        "--approve-markush",
        action="store_true",
        help="Явно одобрить выбранную узкую формулу. Без этого флага --formula только выбирает кандидата и не открывает юридический статус.",
    )
    run_parser.add_argument(
        "--formula",
        "--markush-id",
        default=None,
        help="Выбрать узкий кандидат, например M-CLUSTER_002. Для одобрения дополнительно укажите --accept-formula.",
    )
    run_parser.add_argument("--ocsr", type=Path, help="Свой файл распознавания картинок.")
    run_parser.add_argument("--claims-attestations", type=Path, help="JSON с ручными аттестациями проверяющих; шаблон создаётся в output/claims_attestation_template.json.")
    run_parser.add_argument("--trusted-reviewers", type=Path, help="JSON-реестр доверенных проверяющих, управляемый администратором приложения.")
    run_parser.add_argument("--provider", default="deepseek", help="Модель: deepseek, openai, grok, claude или local.")
    run_parser.add_argument("--model", default="deepseek-chat", help="Имя модели у выбранного провайдера.")
    run_parser.add_argument("--similarity-threshold", type=float, default=0.6, help="Morgan similarity threshold (0, 1].")
    run_parser.add_argument("--adaptive-markush", action="store_true", help="Search exact subfamilies at multiple similarity thresholds.")
    run_parser.add_argument("--offline", action="store_true", help="Disable external LLM calls.")
    run_parser.add_argument("--prior-art-results", type=Path, help="JSON с результатами prior-art-import.")
    run_parser.add_argument("--json", action="store_true", help="Напечатать полный отчёт, а не короткое резюме.")
    args = parser.parse_args(argv)
    if args.command == "prior-art-review":
        from patentbridge.prior_art_review import review_prior_art
        from patentbridge.providers import build_provider

        try:
            if args.input.resolve() == args.output.resolve():
                raise ValueError("Укажите другой файл для отчёта модели.")
            if args.input.stat().st_size > 10 * 1024 * 1024:
                raise ValueError("Файл отчёта превышает 10 МБ.")
            imported = json.loads(args.input.read_text(encoding="utf-8"))
            if not isinstance(imported, dict) or not isinstance(imported.get("hits"), list) or not all(
                    isinstance(item, dict) and item.get("publication_id") for item in imported["hits"]):
                raise ValueError("Ожидается отчёт импорта публикаций.")
            settings = Settings()
            provider = build_provider(settings.provider, settings.resolved_key(), settings.model, settings.temperature)
            review = review_prior_art(imported, provider)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
            print(review["status"], len(review["recommendations"]))
            return 0 if review["status"] in {"REVIEW_REQUIRED", "NO_ACCEPTED_RECOMMENDATIONS"} else 1
        except (OSError, ValueError) as exc:
            print(str(exc))
            return 1
    if args.command == "prior-art-search":
        from xml.etree.ElementTree import ParseError
        import httpx
        from patentbridge.prior_art_import import search_ops

        try:
            if args.output.suffix.lower() != ".json":
                raise ValueError("Для отчёта OPS укажите файл с расширением .json.")
            with httpx.Client(timeout=30, follow_redirects=False) as client:
                result, xml = search_ops(client, args.query, os.getenv("EPO_OPS_KEY"), os.getenv("EPO_OPS_SECRET"),
                                         args.limit, args.cutoff)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.with_suffix(".ops.xml").write_bytes(xml)
            args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"Получено публикаций на странице OPS: {result['unique_publications']}")
        except httpx.HTTPStatusError as exc:
            print(f"EPO OPS вернул HTTP {exc.response.status_code}.")
            return 1
        except httpx.RequestError:
            print("Не удалось связаться с EPO OPS.")
            return 1
        except (OSError, ValueError, ParseError) as exc:
            print(str(exc))
            return 1
        return 0
    if args.command == "prior-art-import":
        from xml.etree.ElementTree import ParseError
        from patentbridge.prior_art_import import import_hits

        try:
            if args.input.resolve() == args.output.resolve():
                raise ValueError("Входной файл и отчёт должны различаться.")
            result = import_hits(args.input, args.source, args.query, args.searched_on, args.cutoff)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"Импортировано публикаций: {result['unique_publications']}")
        except (OSError, ValueError, ParseError) as exc:
            print(str(exc))
            return 1
        return 0
    settings = Settings(
        language=args.language,
        similarity_threshold=args.similarity_threshold,
        adaptive_markush=args.adaptive_markush,
        api_key="" if args.offline else None,
        provider=args.provider,
        model=args.model,
        scheme_path=args.scheme,
        approve_markush=args.accept_formula,
        markush_id=args.formula,
        ocsr_path=args.ocsr,
        claims_attestations_path=args.claims_attestations,
        trusted_reviewers_path=args.trusted_reviewers,
        prior_art_results_path=args.prior_art_results,
    )
    try:
        input_dir = args.input
        if input_dir.is_file() and input_dir.suffix.lower() == ".zip":
            from patentbridge.organizer import prepare_expert
            input_dir = prepare_expert(input_dir, args.output.with_name(args.output.name + "_inputs"))
        report = run(input_dir, args.output, settings)
    except (FileNotFoundError, FileExistsError, ValueError) as exc:
        print(str(exc))
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _summary(report)
    return 0 if report["status"] == "ok" else 1


def _summary(report: dict) -> None:
    claims = {"BLOCKED": "закрыт", "DRAFT": "черновик", "REVIEW_REQUIRED": "требует экспертной проверки"}.get(report.get("claims_status"), report.get("claims_status"))
    print(f"Статус: {report.get('status')}")
    print(f"Соединений: {report.get('compounds')}")
    unified = report.get("unified_markush") or {}
    variants = unified.get("variants") or {}
    if unified.get("status") == "EXACT_SHARED_TEMPLATE":
        totals = " / ".join(str(variants[mode]["total"]) for mode in ("narrow", "medium", "broad") if mode in variants)
        print(f"Единая формула, структуры по уровням: {totals}")
    elif unified:
        print("Единая структурная схема не найдена.")
    print(f"Семейных кандидатов: {report.get('selected_markush_models')}")
    print(f"Пункт формулы: {claims}")
    print(f"Claims Validator: {report.get('claims_validation_status')}; выпуск разрешён: {report.get('claims_export_ready')}")
    print(f"Научные замечания: {report.get('scientific_gap_counts')}")
    print(f"Кандидаты объединения Маркуша: {report.get('markush_merge_candidates')}")
    print(f"Общие методики синтеза: {report.get('shared_synthesis_methods')}")
    print(f"Аудит уровня техники: {report.get('prior_art_status')}")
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
