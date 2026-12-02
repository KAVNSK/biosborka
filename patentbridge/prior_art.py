"""Prior-art cards. The model may paraphrase a card and may not add facts of its own."""

from __future__ import annotations

import json
from pathlib import Path

from patentbridge.config import ROOT

PRIOR_ART_DIR = ROOT / "materials" / "prior_art"
REQUIRED = ("patent_id", "locator", "quote", "topic")


def load_cards(directory: Path | None = None) -> list[dict]:
    source = directory or PRIOR_ART_DIR
    if not source.is_dir():
        return []
    cards = []
    for path in sorted(source.glob("*.json")):
        row = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(row, dict) and all(row.get(key) for key in REQUIRED):
            cards.append({key: str(row[key]) for key in REQUIRED})
    return cards
