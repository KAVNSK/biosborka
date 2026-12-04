"""Advisory Markush-family consolidation outside the CSPE core.

The module never edits or replaces CSPE models. It proposes a merged model
only when the fixed fragments and attachment maps are identical, then checks
that every explicit observed combination reconstructs its source molecule.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

from rdkit import Chem

from patentbridge.config import CSPE_DIR


def _canonical_fragment(smiles: str | None) -> str | None:
    if not smiles:
        return None
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return f"INVALID::{smiles}"
    return Chem.MolToSmiles(mol, canonical=True, isomericSmiles=True)


def _validator():
    if str(CSPE_DIR) not in sys.path:
        sys.path.insert(0, str(CSPE_DIR))
    from cspe.validation.markush_validator import MarkushValidator
    return MarkushValidator()


def propose_consolidations(markush_slots: list[dict], bundle: dict, molecules: list[dict] | None = None, render_dir: Path | None = None) -> dict:
    narrow = next((item for item in markush_slots if item.get("slot") == "conservative"), {})
    models = [m for m in (narrow.get("models") or []) if (m.get("validation") or {}).get("exact_set_match")]
    grouped: dict[tuple, list[dict]] = defaultdict(list)
    for model in models:
        strategy = model.get("strategy")
        if strategy not in {"MULTI_REGION", "RECURSIVE_MULTI_REGION", "VARIABLE_LINKER"}:
            continue
        key = (
            strategy,
            _canonical_fragment(model.get("fragment_a")),
            _canonical_fragment(model.get("fragment_b")),
            _canonical_fragment(model.get("fragment_c")),
        )
        grouped[key].append(model)

    source_by_id = {str(item.get("molecule_id")): item.get("canonical_smiles") for item in (molecules or [])}
    compound_by_molecule = {}
    for item in molecules or []:
        for source in item.get("sources") or []:
            number = ((source.get("metadata") or {}).get("original_properties") or {}).get("Compound_No")
            if number is not None:
                compound_by_molecule[str(item.get("molecule_id"))] = f"C{str(number).strip()}"
                break
    compound_by_id = {item["id"]: item.get("smiles") for item in bundle.get("scientific_data", {}).get("compounds", [])}
    validator = _validator()

    candidates = []
    skipped = []
    for group in grouped.values():
        if len(group) < 2:
            continue
        strategy = group[0]["strategy"]
        merged = {
            "id": f"MERGED-{len(candidates) + 1:03d}",
            "strategy": strategy,
            "fragment_a": group[0].get("fragment_a"),
            "fragment_b": group[0].get("fragment_b"),
            "fragment_c": group[0].get("fragment_c"),
            "source_model_ids": [item["id"] for item in group],
            "source_molecules": [],
            "covered_compound_ids": [],
            "approval": "DRAFT_REQUIRES_EXPERT_REVIEW",
            "allowed_combinations": [],
            "x_variants": {},
            "y_variants": {},
            "r_variants": {},
            "allowed_linkers": [],
        }
        variant_maps: dict[str, dict[str, str]] = {"x_variants": {}, "y_variants": {}, "r_variants": {}}
        reverse_maps: dict[str, dict[str, str]] = {"x_variants": {}, "y_variants": {}, "r_variants": {}}
        linkers_by_canonical: dict[str, dict] = {}
        combination_index: dict[tuple, dict] = {}

        for model in group:
            merged["source_molecules"].extend(model.get("source_molecules") or [])
            merged["covered_compound_ids"].extend(model.get("covered_compound_ids") or [])
            if strategy == "VARIABLE_LINKER":
                for row in model.get("allowed_linkers") or []:
                    smiles = str(row.get("linker_smiles") or "")
                    canonical = _canonical_fragment(smiles)
                    if not canonical or canonical.startswith("INVALID::"):
                        continue
                    item = linkers_by_canonical.get(canonical)
                    if item is None:
                        item = {"variant_id": f"L{len(linkers_by_canonical) + 1}", "linker_smiles": smiles, "source_molecules": []}
                        linkers_by_canonical[canonical] = item
                    item["source_molecules"].extend(row.get("source_molecules") or [])
            else:
                for key in ("x_variants", "y_variants", "r_variants"):
                    for old_id, smiles in (model.get(key) or {}).items():
                        canonical = _canonical_fragment(str(smiles))
                        if not canonical or canonical.startswith("INVALID::"):
                            continue
                        new_id = reverse_maps[key].get(canonical)
                        if new_id is None:
                            prefix = {"x_variants": "X", "y_variants": "Y", "r_variants": "R"}[key]
                            new_id = f"{prefix}{len(reverse_maps[key]) + 1}"
                            reverse_maps[key][canonical] = new_id
                            variant_maps[key][str(old_id)] = new_id
                            merged[key][new_id] = str(smiles)
                        else:
                            variant_maps[key][str(old_id)] = new_id
                for row in model.get("allowed_combinations") or []:
                    remapped = {}
                    for field, key in (("x_id", "x_variants"), ("y_id", "y_variants"), ("r_id", "r_variants")):
                        if row.get(field):
                            old_id = str(row[field])
                            new_id = variant_maps[key].get(old_id)
                            if new_id is None:
                                # Same old label may point to a different fragment in another model;
                                # resolve from that model's own registry before assigning a new label.
                                smiles = (model.get(key) or {}).get(old_id)
                                canonical = _canonical_fragment(str(smiles)) if smiles else None
                                new_id = reverse_maps[key].get(canonical) if canonical else None
                            if new_id is None:
                                raise ValueError(f"Cannot remap {field}={old_id} in {model['id']}")
                            remapped[field] = new_id
                    for field in ("variant_id",):
                        if row.get(field):
                            remapped[field] = str(row[field])
                    key = tuple(sorted(remapped.items()))
                    existing = combination_index.get(key)
                    if existing is None:
                        existing = {**remapped, "source_molecules": []}
                        combination_index[key] = existing
                    existing["source_molecules"].extend(row.get("source_molecules") or [])

        if strategy == "VARIABLE_LINKER":
            merged["allowed_linkers"] = list(linkers_by_canonical.values())
        else:
            merged["allowed_combinations"] = list(combination_index.values())
        merged["source_molecules"] = sorted(set(merged["source_molecules"]))
        merged["covered_compound_ids"] = sorted(set(merged["covered_compound_ids"]), key=lambda x: int(x[1:]) if x[1:].isdigit() else x)

        original_smiles = [compound_by_id[cid] for cid in merged["covered_compound_ids"] if compound_by_id.get(cid)]
        if len(original_smiles) != len(merged["covered_compound_ids"]):
            skipped.append({"source_model_ids": merged["source_model_ids"], "reason": "missing_compound_structure_for_coverage"})
            continue
        try:
            validation = validator.validate(merged, original_smiles)
        except Exception as exc:
            skipped.append({"source_model_ids": merged["source_model_ids"], "reason": f"reconstruction_error: {exc}"})
            continue

        provenance_errors = []
        try:
            enumerated = validator.enumerate_model(merged)
            rows = merged.get("allowed_linkers") if strategy == "VARIABLE_LINKER" else merged.get("allowed_combinations")
            if len(enumerated) != len(rows):
                provenance_errors.append("Combination enumeration count differs from source mapping")
            for fragments, row in zip(enumerated, rows):
                reconstructed = validator.canonicalize(validator.reconstruct(fragments))
                for molecule_id in row.get("source_molecules") or []:
                    source_smiles = source_by_id.get(str(molecule_id))
                    if not source_smiles:
                        provenance_errors.append(f"Missing source molecule {molecule_id}")
                    elif validator.canonicalize(source_smiles) != reconstructed:
                        provenance_errors.append(f"Source molecule mismatch: {molecule_id}")
        except Exception as exc:
            provenance_errors.append(f"Provenance reconstruction error: {exc}")

        validation["provenance_errors"] = sorted(set(provenance_errors))
        validation["exact_set_match"] = bool(validation.get("exact_set_match")) and not provenance_errors
        merged["validation"] = validation
        merged["status"] = "EXACT_SET_MATCH_PENDING_EXPERT_REVIEW" if validation["exact_set_match"] else "REJECTED"
        merged["note"] = (
            "Advisory consolidation only. The original CSPE models remain unchanged; explicit combinations are retained and no Cartesian product is authorised."
        )
        if validation["exact_set_match"]:
            if render_dir is not None:
                try:
                    render_dir = Path(render_dir)
                    render_dir.mkdir(parents=True, exist_ok=True)
                    from cspe.markush import render
                    from patentbridge.depict import redraw_formula
                    svg_path = render_dir / f"{merged['id']}.svg"
                    png_path = render_dir / f"{merged['id']}.png"
                    render(merged, svg_path)
                    redraw_formula(merged, png_path)
                    merged["figure_svg"] = str(svg_path)
                    merged["figure_png"] = str(png_path)
                except Exception as exc:
                    merged["figure_error"] = str(exc)
            candidates.append(merged)
        else:
            skipped.append({"source_model_ids": merged["source_model_ids"], "reason": "merged model failed exact-set or provenance validation", "validation": validation})

    return {
        "status": "CANDIDATES_FOR_EXPERT_REVIEW" if candidates else "NO_SAFE_MERGE_CANDIDATES",
        "candidates": candidates,
        "skipped": skipped,
        "core_modified": False,
        "claim_eligible": False,
        "limitations": [
            "Only models with identical canonical fixed fragments and the same strategy are considered.",
            "All original observed combinations are retained explicitly; no Cartesian expansion is performed.",
            "A successful graph reconstruction is not a legal scope, novelty or inventive-step opinion.",
            "Merged candidates are not fed back into CSPE or claims unless separately approved by a human reviewer.",
        ],
    }
