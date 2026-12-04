"""Run the vendored CSPE pipeline on one SDF."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from patentbridge.config import CSPE_DIR
from patentbridge.depict import place_cubane


def run_cspe(sdf_path: Path, output_dir: Path, threshold: float = 0.6, ocsr: dict | None = None, companion_files: list[Path] | None = None, adaptive_markush: bool = False) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    if any(output_dir.iterdir()):
        raise FileExistsError(f"CSPE output directory must be empty: {output_dir}")
    staging = output_dir.parent / f"{output_dir.name}_input"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    shutil.copy(sdf_path, staging / sdf_path.name)
    if ocsr and companion_files:
        for path in companion_files:
            shutil.copy(path, staging / path.name)
    if str(CSPE_DIR) not in sys.path:
        sys.path.insert(0, str(CSPE_DIR))
    from cspe.pipeline import CSPEPipeline

    report = CSPEPipeline(
        similarity_threshold=threshold, ocsr=ocsr, adaptive_markush=adaptive_markush,
        depiction_layout=place_cubane,
    ).run(staging, output_dir)
    mcs_path = output_dir / "mcs_report.json"
    return {
        "report": report,
        "molecules": json.loads((output_dir / "molecules.json").read_text(encoding="utf-8")),
        "models": json.loads((output_dir / "selected_markush_models.json").read_text(encoding="utf-8")),
        "clusters": json.loads((output_dir / "clusters.json").read_text(encoding="utf-8")),
        "mcs": json.loads(mcs_path.read_text(encoding="utf-8")) if mcs_path.is_file() else [],
    }
