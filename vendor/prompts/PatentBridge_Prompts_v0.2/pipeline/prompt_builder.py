#!/usr/bin/env python3
"""Provider-neutral PatentBridge prompt builder. Does not call an LLM API."""
import argparse
import json
from pathlib import Path

TASKS = {
    "planning": "01_patent_planning.md",
    "summary": "02_summary.md",
    "detailed_description": "03_detailed_description.md",
    "examples": "04_examples.md",
    "claims": "05_claims.md",
    "assertion_extraction": "06_assertion_extraction.md",
    "semantic_validation": "07_semantic_validation.md",
    "correction": "08_correction.md",
}

def build(task, bundle, root):
    if task not in TASKS:
        raise ValueError("Unknown task: " + task)
    system = (root / "prompts/00_common_system.md").read_text(encoding="utf-8")
    specific = (root / "prompts" / TASKS[task]).read_text(encoding="utf-8")
    output_schema = json.loads((root / "schemas/prompt_output_schema_v0.2.0.json").read_text(encoding="utf-8"))
    input_schema = json.loads((root / "schemas/prompt_input_contract_v0.2.0.json").read_text(encoding="utf-8"))
    evidence_policy = json.loads((root / "schemas/evidence_admissibility_policy_v0.2.json").read_text(encoding="utf-8"))
    regulatory_all = json.loads((root / "schemas/regulatory_rules_ru_v0.3.json").read_text(encoding="utf-8"))
    section_all = json.loads((root / "schemas/section_requirements_ru_v0.3.json").read_text(encoding="utf-8"))
    rule_ids = {
        "planning": {f"NR{i:02d}" for i in range(1,22)} | {"PP01","PP02","PP03"},
        "summary": {"NR03","NR07","NR08","PP01","PP03"},
        "detailed_description": {"NR03","NR07","NR08","NR09","NR11","NR14","NR15","NR21","PP02","PP03"},
        "examples": {"NR03","NR10","NR11","NR12","NR13","NR14","NR15","NR21","PP03"},
        "claims": {"NR02","NR03","NR09","NR11","NR13","NR14","NR15","NR16","NR17","NR18","NR21","PP01","PP02","PP03"},
        "assertion_extraction": set(),
        "semantic_validation": {"NR08","NR11","NR16","NR17","PP01","PP02","PP03"},
        "correction": {"NR08","NR16","NR17","PP01","PP02","PP03"},
    }[task]
    regulatory_rules = dict(regulatory_all)
    regulatory_rules["rules"] = [r for r in regulatory_all.get("rules",[]) if r.get("id") in rule_ids]
    block_key = {"summary":"SUMMARY","detailed_description":"DETAILED_DESCRIPTION","examples":"EXAMPLES","claims":"CLAIMS"}.get(task)
    section_requirements = dict(section_all)
    section_requirements["hackathon_blocks"] = (
        {block_key: section_all.get("hackathon_blocks",{}).get(block_key,{})}
        if block_key else section_all.get("hackathon_blocks",{})
    )
    user = (
        "Выполни задачу task_name=" + task + " по приложенному JSON-пакету. "
        "JSON-пакет — единственный источник проектных фактов. Не дополняй его внешними знаниями.\n\n"
        "TASK_PROMPT:\n" + specific +
        "\n\nINPUT_SCHEMA_JSON:\n" + json.dumps(input_schema, ensure_ascii=False, indent=2) +
        "\n\nOUTPUT_SCHEMA_JSON:\n" + json.dumps(output_schema, ensure_ascii=False, indent=2) +
        "\n\nCLAIM_SCHEMA_BINDING:\n" +
        ("См. точную встроенную копию исходной Claim Schema в OUTPUT_SCHEMA_JSON -> $defs.claimSidecarSchema." if task == "claims" else "Не требуется для этой задачи; claims_sidecar должен быть null, если он не передан из prior output.") +
        "\n\nEVIDENCE_ADMISSIBILITY_POLICY_JSON:\n" + json.dumps(evidence_policy, ensure_ascii=False, indent=2) +
        "\n\nREGULATORY_RULES_RU_JSON:\n" + json.dumps(regulatory_rules, ensure_ascii=False, indent=2) +
        "\n\nSECTION_REQUIREMENTS_RU_JSON:\n" + json.dumps(section_requirements, ensure_ascii=False, indent=2) +
        "\n\nINPUT_BUNDLE_JSON:\n" + json.dumps(bundle, ensure_ascii=False, indent=2)
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", choices=TASKS, required=True)
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--validate", action="store_true", help="Validate input bundle before building messages.")
    args = ap.parse_args()
    root = Path(__file__).resolve().parents[1]
    bundle = json.loads(Path(args.input).read_text(encoding="utf-8"))
    if args.validate:
        from validate_bundle import validate_bundle
        errors = validate_bundle(bundle, root)
        if errors:
            raise SystemExit("Input validation failed:\n- " + "\n- ".join(errors))
    messages = build(args.task, bundle, root)
    Path(args.out).write_text(json.dumps(messages, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Prompt messages built. No LLM API call was made.")

if __name__ == "__main__":
    main()
