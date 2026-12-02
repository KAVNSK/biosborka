#!/usr/bin/env python3
"""Classify evidence records for preflight. Eligibility is not proof of scientific sufficiency."""
import json
from pathlib import Path

def classify_evidence(bundle):
    sd = bundle.get("scientific_data", {})
    sources = {s.get("id"): s for s in sd.get("sources", [])}
    findings = []
    for ev in sd.get("evidence", []):
        src = sources.get(ev.get("source_id"), {})
        role = src.get("role")
        verification = ev.get("verification")
        readability = ev.get("readability")
        kind = ev.get("kind")
        if sd.get("dataset_kind") == "REAL" and role == "DEMO":
            status, reason = "BLOCK_SOURCE", "DEMO source is not admissible as project evidence in a REAL dataset."
        elif role == "REFERENCE":
            status, reason = "REFERENCE_ONLY", "May be used only for prior-art/reference context, not project experimental facts."
        elif role == "DEMO" and sd.get("dataset_kind") == "SYNTHETIC_TEST":
            status, reason = "DEMO_ONLY", "May be used to test behavior, not as evidence for a real project."
        elif role != "PROJECT_DATA":
            status, reason = "REVIEW", "Source role is not PROJECT_DATA."
        elif verification == "CONFLICTING":
            status, reason = "REVIEW", "Conflicting evidence; retain all source paths until resolved."
        elif verification != "VERIFIED" or readability != "PASS":
            status, reason = "REVIEW", "Provenance/transcription or readability gate is incomplete."
        elif kind in ("PREDICTED", "HYPOTHETICAL", "UNKNOWN"):
            status, reason = "REVIEW_ONLY", "Prediction/hypothesis/unknown cannot support an established experimental fact."
        elif kind == "CALCULATED" and not ev.get("transformation"):
            status, reason = "REVIEW", "Calculated evidence lacks a recorded transformation."
        else:
            status, reason = "ELIGIBLE_FOR_ASSERTION_REVIEW", "Evidence passes preliminary source/readability gates; assertion-specific sufficiency is still unassessed."
        findings.append({
            "evidence_id": ev.get("id"),
            "source_id": ev.get("source_id"),
            "source_role": role,
            "kind": kind,
            "verification": verification,
            "readability": readability,
            "preflight_status": status,
            "reason": reason
        })
    return findings

def main():
    import argparse
    ap=argparse.ArgumentParser()
    ap.add_argument("--input",required=True)
    args=ap.parse_args()
    bundle=json.loads(Path(args.input).read_text(encoding="utf-8"))
    print(json.dumps(classify_evidence(bundle),ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
