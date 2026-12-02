"""Scaffold recovery. A valid graph is returned unchanged. Cubane lookup uses the archived selection."""

from __future__ import annotations

import csv
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"


def load_scaffold_library(path: Path | None = None) -> dict:
    source = path or (DATA / "scaffolds.json")
    return json.loads(source.read_text(encoding="utf-8"))


def load_cubane_index(path: Path | None = None) -> dict[str, dict]:
    source = path or (DATA / "hybrid_selection.csv")
    index = {}
    with source.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            index[row["file"]] = row
    return index


def recover(image, raw_prediction, scaffold_library, optional_roi=None, cubane_index=None) -> dict:
    """Return a recovery record. Does not replace a graph that is already valid."""

    prediction = raw_prediction or {}
    status = str(prediction.get("validation_status") or prediction.get("status") or "").upper()
    predicted = prediction.get("predicted_smiles") or prediction.get("selected_smiles")
    if status in {"VALID", "CONSENSUS", "OCSR_CONSENSUS"} and predicted:
        return {
            "candidates": [predicted],
            "selected_smiles": predicted,
            "scores": {},
            "method": "unchanged_valid_graph",
            "status": "UNCHANGED",
            "review_required": False,
            "provenance": {"reason": "valid graph is not overwritten", "roi": optional_roi},
        }

    library = scaffold_library or {}
    if "cubane" not in library:
        return _review("unknown_scaffold", "Библиотека не содержит каркас cubane.")

    name = _image_name(image)
    index = cubane_index if cubane_index is not None else load_cubane_index()
    row = index.get(name)
    if row is None:
        return _review("no_saved_prediction", "Для этой картинки нет сохранённого результата SRE.")
    return {
        "candidates": [row["selected_smiles"]],
        "selected_smiles": row["selected_smiles"],
        "scores": {"attachment_distance": row.get("attachment_distance")},
        "method": row.get("selection_method") or "archived_hybrid",
        "status": "CANDIDATE_SELECTED",
        "review_required": True,
        "provenance": {
            "file": name,
            "archive": "hybrid_selection.csv",
            "live_molnextr": False,
            "roi": optional_roi,
        },
    }


def _image_name(image) -> str:
    if image is None:
        return ""
    if isinstance(image, Path):
        return image.name
    text = str(image)
    return Path(text).name


def _review(status: str, message: str) -> dict:
    return {
        "candidates": [],
        "selected_smiles": None,
        "scores": {},
        "method": None,
        "status": "REVIEW_REQUIRED",
        "review_required": True,
        "provenance": {"reason": status, "message": message, "live_molnextr": False},
    }
