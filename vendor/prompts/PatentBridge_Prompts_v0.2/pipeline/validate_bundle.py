#!/usr/bin/env python3
"""JSON Schema and cross-reference validation for PatentBridge v0.2 input bundles."""
import json
from pathlib import Path
from jsonschema import Draft202012Validator

def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def validate_bundle(bundle, root):
    root = Path(root)
    errors = []
    schema = load_json(root / "schemas/prompt_input_contract_v0.2.0.json")
    validator = Draft202012Validator(schema)
    for err in sorted(validator.iter_errors(bundle), key=lambda e: list(map(str, e.absolute_path))):
        path = ".".join(map(str, err.absolute_path)) or "<root>"
        errors.append(f"SCHEMA {path}: {err.message}")

    sd = bundle.get("scientific_data", {})
    sources = sd.get("sources", [])
    evidence = sd.get("evidence", [])
    source_ids = [x.get("id") for x in sources]
    evidence_ids = [x.get("id") for x in evidence]
    compound_ids = [x.get("id") for x in sd.get("compounds", [])]
    synthesis_ids = [x.get("id") for x in sd.get("syntheses", [])]
    assay_ids = [x.get("id") for x in sd.get("assays", [])]

    def duplicates(values, label):
        vals = [v for v in values if v is not None]
        seen, dup = set(), set()
        for v in vals:
            if v in seen:
                dup.add(v)
            seen.add(v)
        for v in sorted(dup):
            errors.append(f"REFERENCE duplicate {label}: {v}")

    duplicates(source_ids, "source_id")
    duplicates(evidence_ids, "evidence_id")
    for collection, label in [
        (sd.get("compounds", []), "compound_id"),
        (sd.get("markush", []), "markush_id"),
        (sd.get("syntheses", []), "synthesis_id"),
        (sd.get("characterizations", []), "characterization_id"),
        (sd.get("assays", []), "assay_id"),
        (sd.get("results", []), "result_id"),
    ]:
        duplicates([x.get("id") for x in collection], label)

    source_set, evidence_set = set(source_ids), set(evidence_ids)
    for ev in evidence:
        if ev.get("source_id") not in source_set:
            errors.append(f"REFERENCE evidence {ev.get('id')}: unknown source_id {ev.get('source_id')}")
    for key in ["compounds","markush","syntheses","characterizations","assays","results","assertions"]:
        for rec in sd.get(key, []):
            for eid in rec.get("evidence_ids", []):
                if eid not in evidence_set:
                    errors.append(f"REFERENCE {key}/{rec.get('id')}: unknown evidence_id {eid}")

    compound_set, assay_set = set(compound_ids), set(assay_ids)
    for key in ["syntheses","characterizations","results"]:
        for rec in sd.get(key, []):
            if rec.get("compound_id") not in compound_set:
                errors.append(f"REFERENCE {key}/{rec.get('id')}: unknown compound_id {rec.get('compound_id')}")
    for res in sd.get("results", []):
        if res.get("assay_id") not in assay_set:
            errors.append(f"REFERENCE result {res.get('id')}: unknown assay_id {res.get('assay_id')}")

    tc = bundle.get("task_context", {})
    for eid in (tc.get("technical_problem_evidence_ids", []) +
                tc.get("technical_result_evidence_ids", []) +
                tc.get("medical_use_evidence_ids", [])):
        if eid not in evidence_set:
            errors.append(f"REFERENCE task_context: unknown evidence_id {eid}")

    selected = bundle.get("selected_markush_id")
    handoff = bundle.get("markush_handoff")
    markush_by_id = {m.get("id"): m for m in sd.get("markush", [])}
    if handoff is not None:
        if selected != handoff.get("markush_id"):
            errors.append("MARKUSH selected_markush_id does not match markush_handoff.markush_id")
        source_markush = markush_by_id.get(handoff.get("markush_id"))
        if source_markush is None:
            errors.append("MARKUSH handoff markush_id is absent from scientific_data.markush")
        else:
            if source_markush.get("approval") != "APPROVED":
                errors.append("MARKUSH scientific_data entry is not APPROVED")
            if source_markush.get("representation") != handoff.get("representation"):
                errors.append("MARKUSH handoff representation differs from Scientific Data representation")
            if set(source_markush.get("covered_compound_ids", [])) != set(handoff.get("covered_compound_ids", [])):
                errors.append("MARKUSH handoff covered_compound_ids differ from Scientific Data")
        for eid in handoff.get("evidence_ids", []):
            if eid not in evidence_set:
                errors.append(f"MARKUSH handoff has unknown evidence_id {eid}")
        for constraint in handoff.get("constraints", []):
            for eid in constraint.get("evidence_ids", []):
                if eid not in evidence_set:
                    errors.append(f"MARKUSH constraint {constraint.get('constraint_id')} has unknown evidence_id {eid}")
    # A selected Markush without a normalized/approved handoff is a planning gap, not an input-schema failure.
    # Claims Prompt will remain blocked until the handoff is supplied.

    known_entity_ids = set(compound_ids) | set(assay_ids) | set(synthesis_ids)
    known_entity_ids |= {x.get("id") for x in sd.get("characterizations", [])}
    known_entity_ids |= {x.get("id") for x in sd.get("results", [])}
    known_entity_ids |= {x.get("id") for x in sd.get("markush", [])}
    for rel in bundle.get("unresolved_relationships", []):
        if rel.get("source_id") not in source_set:
            errors.append(f"UNRESOLVED {rel.get('id')}: unknown source_id {rel.get('source_id')}")
        for eid in rel.get("evidence_ids", []):
            if eid not in evidence_set:
                errors.append(f"UNRESOLVED {rel.get('id')}: unknown evidence_id {eid}")
        for candidate_id in rel.get("candidate_entity_ids", []):
            if candidate_id not in known_entity_ids:
                errors.append(f"UNRESOLVED {rel.get('id')}: unknown candidate_entity_id {candidate_id}")

    for ev in evidence:
        source = next((s for s in sources if s.get("id") == ev.get("source_id")), None)
        if source and sd.get("dataset_kind") == "REAL" and source.get("role") == "DEMO":
            errors.append(f"PROVENANCE REAL dataset contains DEMO source: {source.get('id')}")
    return errors

def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    args = ap.parse_args()
    bundle = load_json(args.input)
    errors = validate_bundle(bundle, args.root)
    if errors:
        print("FAIL")
        for error in errors:
            print("- " + error)
        raise SystemExit(1)
    print("PASS: input schema and cross-reference checks.")
    print("Note: Evidence admissibility and scientific/legal sufficiency require dedicated validation.")

if __name__ == "__main__":
    main()
