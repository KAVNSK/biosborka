"""Run settings. Language and the model provider are chosen here, not in the pipeline code."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INPUTS_DIR = ROOT / "inputs"
ROLE4_DIR = ROOT / "vendor" / "role4"
CSPE_DIR = ROOT / "vendor" / "CSPE"
PROMPTS_DIR = ROOT / "vendor" / "prompts" / "PatentBridge_Prompts_v0.2"
SCHEME_PATH = Path(__file__).resolve().parent / "data" / "activity_scheme.json"
EXPERT_SCHEME_PATH = SCHEME_PATH.with_name("expert_activity_scheme.json")


def load_env(path: Path | None = None) -> None:
    """Load KEY=VALUE pairs. A variable already set in the process is left as it is."""

    source = path or (ROOT / ".env")
    if not source.is_file():
        return
    for line in source.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()


@dataclass
class Settings:
    language: str = "ru"
    provider: str = "deepseek"
    model: str = "deepseek-chat"
    api_key: str | None = None
    approve_markush: bool = False
    approve_image: bool = False
    markush_id: str | None = None
    scheme_path: Path | None = None
    ocsr_path: Path | None = None
    classes_path: Path | None = None
    technical_problem: str = ""
    technical_result: str = ""
    temperature: float = 0.0
    similarity_threshold: float = 0.6
    adaptive_markush: bool = False
    claims_attestations_path: Path | None = None
    trusted_reviewers_path: Path | None = None
    prior_art_results_path: Path | None = None

    def resolved_key(self) -> str | None:
        if self.api_key == "":
            return None
        if self.api_key:
            return self.api_key
        return os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("PATENTBRIDGE_API_KEY")


def load_scheme(path: Path | None = None) -> dict:
    """Activity bins. The default file is used when the run does not pass another one."""

    import json

    source = Path(path) if path else SCHEME_PATH
    if not source.is_file():
        raise FileNotFoundError(f"Нет файла схемы активности: {source}")
    scheme = json.loads(source.read_text(encoding="utf-8"))
    bins = scheme.get("bins") if isinstance(scheme, dict) else None
    if not isinstance(bins, list) or not bins or "boundary_rule" not in scheme:
        raise ValueError("В схеме активности нужны boundary_rule и непустой список bins.")
    for row in bins:
        if not isinstance(row, dict) or "label" not in row or "max" not in row:
            raise ValueError("У каждой границы схемы нужны label и max.")
    return scheme


def default_scheme() -> dict:
    return load_scheme(SCHEME_PATH)
