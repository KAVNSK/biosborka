"""HTTP API for participant 2. It calls the same run function as the CLI."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from patentbridge.config import Settings
from patentbridge.page import (
    PAGE,
    accept_page_formula,
    accept_page_image,
    class_rows_from_form,
    compound_png,
    docx_path,
    figure_file,
    key_is_saved,
    slot_figure,
    source_image,
    start_page_run,
    view_for,
)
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
    adaptive_markush: bool = False
    prior_art_results_path: str | None = None
    claims_attestations_path: str | None = None
    trusted_reviewers_path: str | None = None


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
        adaptive_markush=body.adaptive_markush,
        prior_art_results_path=Path(body.prior_art_results_path) if body.prior_art_results_path else None,
        claims_attestations_path=Path(body.claims_attestations_path) if body.claims_attestations_path else None,
        trusted_reviewers_path=Path(body.trusted_reviewers_path) if body.trusted_reviewers_path else None,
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


@app.get("/")
def home():
    return FileResponse(PAGE, media_type="text/html; charset=utf-8")


@app.get("/ui/key")
def key_status() -> dict:
    return {"saved": key_is_saved()}


class FormulaChoice(BaseModel):
    markush_id: str
    approve: bool = False


class ImageStructure(BaseModel):
    number: int
    smiles: str


@app.post("/ui/runs")
async def create_page_run(
    sdf: UploadFile = File(...),
    xlsx: UploadFile = File(...),
    bio: UploadFile = File(...),
    synth: UploadFile = File(...),
    language: str = Form("ru"),
    limit_a: str = Form("50"),
    limit_b: str = Form("1000"),
    limit_c: str = Form("10000"),
    compress: str | None = Form(None),
    api_key: str = Form(""),
    molscribe_python: str = Form(""),
    decimer_python: str = Form(""),
    segmentation_python: str = Form(""),
    checkpoint: UploadFile | None = File(None),
    class_variant: list[str] | None = Form(None),
    class_smarts: list[str] | None = Form(None),
    class_replacement: list[str] | None = Form(None),
    technical_problem: str = Form(""),
    technical_result: str = Form(""),
    herg_xlsx: UploadFile | None = File(None),
    herg_docx: UploadFile | None = File(None),
    pk_xlsx: UploadFile | None = File(None),
    pk_docx: UploadFile | None = File(None),
    lcms_docx: UploadFile | None = File(None),
    project_brief: UploadFile | None = File(None),
    prior_art_results: UploadFile | None = File(None),
    adaptive: str | None = Form(None),
) -> dict:
    uploads = {
        "sdf": (sdf.filename or "structures.sdf", await sdf.read()),
        "xlsx": (xlsx.filename or "table.xlsx", await xlsx.read()),
        "bio": (bio.filename or "bio.docx", await bio.read()),
        "synth": (synth.filename or "synth.docx", await synth.read()),
    }
    for key, upload in (("herg_xlsx", herg_xlsx), ("herg_docx", herg_docx), ("pk_xlsx", pk_xlsx), ("pk_docx", pk_docx), ("lcms_docx", lcms_docx), ("project_brief", project_brief)):
        if upload and upload.filename:
            uploads[key] = (upload.filename, await upload.read())
    if prior_art_results and prior_art_results.filename:
        payload = await prior_art_results.read(10 * 1024 * 1024 + 1)
        if len(payload) > 10 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="Отчёт патентного поиска превышает 10 МБ.")
        uploads["prior_art_results"] = (prior_art_results.filename, payload)
    checkpoint_payload = None
    if checkpoint is not None and checkpoint.filename:
        payload = await checkpoint.read()
        if payload:
            checkpoint_payload = (checkpoint.filename, payload)
    try:
        rows = class_rows_from_form(_form_list(class_variant), _form_list(class_smarts), _form_list(class_replacement))
        started = start_page_run(
            uploads,
            language=language,
            limit_a=limit_a,
            limit_b=limit_b,
            limit_c=limit_c,
            compress=compress is not None,
            api_key=api_key,
            interpreters={
                "molscribe_python": molscribe_python,
                "decimer_python": decimer_python,
                "segmentation_python": segmentation_python,
            },
            checkpoint=checkpoint_payload,
            class_rows=rows,
            technical_problem=technical_problem,
            technical_result=technical_result,
            adaptive_markush=adaptive is not None,
        )
    except (FileNotFoundError, FileExistsError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    RUNS[started["run_id"]] = started["report"]
    return {"run_id": started["run_id"], "view": started["view"]}


@app.post("/ui/runs/{run_id}/image")
def accept_image(run_id: str, body: ImageStructure) -> dict:
    try:
        chosen = accept_page_image(run_id, body.number, body.smiles)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    RUNS[run_id] = chosen["report"]
    return {"run_id": run_id, "view": chosen["view"]}


@app.post("/ui/runs/{run_id}/formula")
def choose_formula(run_id: str, body: FormulaChoice) -> dict:
    try:
        chosen = accept_page_formula(run_id, body.markush_id, approve=body.approve)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    RUNS[run_id] = chosen["report"]
    return {"run_id": run_id, "view": chosen["view"]}


@app.get("/ui/runs/{run_id}")
def page_run(run_id: str) -> dict:
    try:
        return view_for(run_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/ui/runs/{run_id}/figure/{model_id}")
def page_figure(run_id: str, model_id: str):
    try:
        path = figure_file(run_id, model_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(path, media_type="image/png")


@app.get("/ui/runs/{run_id}/slot-figure/{name}")
def page_slot_figure(run_id: str, name: str):
    try:
        path = slot_figure(run_id, name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(path, media_type="image/png")


@app.get("/ui/runs/{run_id}/source-image/{number}")
def page_source_image(run_id: str, number: int):
    try:
        path = source_image(run_id, number)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(path, media_type="image/png")


@app.get("/ui/runs/{run_id}/compound/{compound_id}")
def page_compound(run_id: str, compound_id: str):
    try:
        payload = compound_png(run_id, compound_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(payload, media_type="image/png")


@app.get("/ui/runs/{run_id}/docx")
def page_docx(run_id: str):
    try:
        path = docx_path(run_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="application.docx",
    )


def _form_list(value: list[str] | str | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def _report(run_id: str) -> dict:
    if run_id not in RUNS:
        raise HTTPException(status_code=404, detail="Прогон не найден.")
    return RUNS[run_id]


@app.get("/ui/runs/{run_id}/artifact/{name}")
def artifact(run_id: str, name: str):
    allowed = {"scientific_review.docx", "run_report.json", "claims_validation.json", "claims_sidecar.json", "scientific_gap_report.json", "markush_consolidation.json", "synthesis_organization.json", "sar_report.json", "prior_art_audit.json", "model_review.json"}
    allowed.add("pct_claims.json")
    allowed.update(f"unified_{mode}.{suffix}" for mode in ("narrow", "medium", "broad") for suffix in ("png", "json"))
    if name not in allowed:
        raise HTTPException(status_code=404, detail="Файл недоступен")
    try:
        path = docx_path(run_id).parent / name
        if not path.is_file(): raise FileNotFoundError(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Файл не найден") from exc
    return FileResponse(path, filename=name)
