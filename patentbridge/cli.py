"""Command line entry. The same run is exposed by the API."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from patentbridge.config import Settings
from patentbridge.pipeline import run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Собрать бланк патентной заявки из файлов проекта.")
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run", help="Прогнать входную папку и записать JSON и DOCX.")
    run_parser.add_argument("--input", required=True, type=Path)
    run_parser.add_argument("--output", required=True, type=Path)
    run_parser.add_argument("--language", choices=("ru", "en"), default="ru")
    run_parser.add_argument("--provider", default="deepseek")
    run_parser.add_argument("--model", default="deepseek-chat")
    run_parser.add_argument("--scheme", type=Path, help="JSON со своими границами IC50.")
    run_parser.add_argument("--approve-markush", action="store_true", help="Утвердить единственную узкую формулу.")
    run_parser.add_argument("--markush-id", default=None, help="Идентификатор узкой формулы, которую выбирает человек.")
    run_parser.add_argument("--ocsr", type=Path, help="JSON с путями к своим программам и весам распознавания.")
    args = parser.parse_args(argv)
    settings = Settings(
        language=args.language,
        provider=args.provider,
        model=args.model,
        scheme_path=args.scheme,
        approve_markush=args.approve_markush,
        markush_id=args.markush_id,
        ocsr_path=args.ocsr,
    )
    report = run(args.input, args.output, settings)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
