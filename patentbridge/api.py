"""HTTP API for participant 2. It calls the same run function as the CLI."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from patentbridge.config import Settings
from patentbridge.pipeline import run

app = FastAPI(title="PatentBridge", version="0.1.0")
RUNS: dict[str, dict] = {}


class RunRequest(BaseModel):
    input_dir: str
    output_dir: str
    language: str = Field(default="ru", pattern="^(ru|en)$")
    provider: str = "deepseek"
    model: str = "deepseek-chat"
    scheme_path: str | None = None
    approve_markush: bool = False
    markush_id: str | None = None
    ocsr_path: str | None = None


@app.post("/runs")
def create_run(body: RunRequest) -> dict:
    run_id = uuid.uuid4().hex[:12]
    settings = Settings(
        language=body.language,
        provider=body.provider,
        model=body.model,
        scheme_path=Path(body.scheme_path) if body.scheme_path else None,
        approve_markush=body.approve_markush,
        markush_id=body.markush_id,
        ocsr_path=Path(body.ocsr_path) if body.ocsr_path else None,
    )
    try:
        report = run(Path(body.input_dir), Path(body.output_dir), settings)
    except (FileNotFoundError, FileExistsError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    RUNS[run_id] = report
    return {"run_id": run_id, "report": report}


@app.get("/runs/{run_id}")
def get_run(run_id: str) -> dict:
    if run_id not in RUNS:
        raise HTTPException(status_code=404, detail="Прогон не найден.")
    return RUNS[run_id]


@app.get("/runs/{run_id}/bundle")
def download_bundle(run_id: str):
    report = _report(run_id)
    return FileResponse(report["outputs"]["bundle"], media_type="application/json", filename="bundle.json")


@app.get("/runs/{run_id}/docx")
def download_docx(run_id: str):
    report = _report(run_id)
    return FileResponse(
        report["outputs"]["docx"],
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="application.docx",
    )


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


def _report(run_id: str) -> dict:
    if run_id not in RUNS:
        raise HTTPException(status_code=404, detail="Прогон не найден.")
    return RUNS[run_id]
