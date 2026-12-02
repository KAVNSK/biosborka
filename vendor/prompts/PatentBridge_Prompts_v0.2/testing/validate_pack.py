#!/usr/bin/env python3
from pathlib import Path
import json, csv, hashlib, sys, subprocess, tempfile
from jsonschema import Draft202012Validator

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def load(rel):
    return json.loads((ROOT/rel).read_text(encoding="utf-8"))

required=[
 "prompts/00_common_system.md","prompts/01_patent_planning.md","prompts/02_summary.md",
 "prompts/03_detailed_description.md","prompts/04_examples.md","prompts/05_claims.md",
 "prompts/06_assertion_extraction.md","prompts/07_semantic_validation.md","prompts/08_correction.md",
 "schemas/scientific_schema_v0.1.0.json","schemas/claim_schema_v0.2.0.json",
 "schemas/prompt_input_contract_v0.2.0.json","schemas/prompt_output_schema_v0.2.0.json",
 "schemas/evidence_admissibility_policy_v0.2.json","schemas/contract_binding_manifest.json",
 "pipeline/generation_pipeline_v0.2.0.json","pipeline/prompt_builder.py",
 "pipeline/validate_bundle.py","pipeline/evidence_gate.py"
]
missing=[p for p in required if not (ROOT/p).is_file()]
assert not missing, "Missing files: "+repr(missing)

for rel in required:
    if rel.endswith(".json"):
        load(rel)

for rel in ["schemas/scientific_schema_v0.1.0.json","schemas/claim_schema_v0.2.0.json",
            "schemas/prompt_input_contract_v0.2.0.json","schemas/prompt_output_schema_v0.2.0.json"]:
    Draft202012Validator.check_schema(load(rel))

input_schema=load("schemas/prompt_input_contract_v0.2.0.json")
output_schema=load("schemas/prompt_output_schema_v0.2.0.json")
assert {k:v for k,v in input_schema["$defs"]["scientificDataSchema"].items() if k!="$id"} == load("schemas/scientific_schema_v0.1.0.json")
assert {k:v for k,v in output_schema["$defs"]["claimSidecarSchema"].items() if k!="$id"} == load("schemas/claim_schema_v0.2.0.json")

from pipeline.validate_bundle import validate_bundle
sample=load("examples/sample_input_bundle_SYNTHETIC_v0.2.json")
input_errors=validate_bundle(sample,ROOT)
assert not input_errors, "Synthetic input failed: "+repr(input_errors)
selected_without_handoff=dict(sample)
selected_without_handoff["selected_markush_id"]="MK-NOT-HANDED-OFF"
assert not validate_bundle(selected_without_handoff,ROOT), "A missing Markush handoff should block Claims, not prevent Planning."

# A handoff that cannot be matched to the Scientific Data Markush record is a hard cross-reference error.
bad_handoff=json.loads(json.dumps(sample))
bad_handoff["selected_markush_id"]="MK-1"
bad_handoff["markush_handoff"]={
 "markush_id":"MK-1","approval":"APPROVED","selected_by_user":True,"mode":"FINITE_INDEPENDENT",
 "representation":"SYNTHETIC TEST ONLY","variables":{"R1":["H"]},"constraints":[],
 "covered_compound_ids":[],"evidence_ids":[]
}
assert any("absent from scientific_data.markush" in e for e in validate_bundle(bad_handoff,ROOT))

# An unverified source fragment must be REVIEW-only in the evidence preflight.
from pipeline.evidence_gate import classify_evidence
evidence_test=json.loads(json.dumps(sample))
evidence_test["scientific_data"]["sources"]=[{"id":"SRC-TEST","filename":"synthetic.txt","language":"ru","role":"PROJECT_DATA"}]
evidence_test["scientific_data"]["evidence"]=[{
 "id":"EV-TEST","source_id":"SRC-TEST","locator":"test line 1","original_text":"synthetic placeholder",
 "verification":"UNVERIFIED","readability":"PASS","kind":"EXPERIMENTAL","transformation":None
}]
assert classify_evidence(evidence_test)[0]["preflight_status"]=="REVIEW"

# Validate the Output Schema including the external Claim Schema reference.
out_schema=load("schemas/prompt_output_schema_v0.2.0.json")
sidecar={
 "version":"0.2.0","project_id":"SYNTHETIC_EXAMPLE","jurisdiction":"RU",
 "models":[],"claims":[],"claim_features":[],"scope_extensions":[],"language":"ru"
}
section={"status":"NOT_GENERATED","content":"","paragraphs":[],"limitations":[]}
minimal_output={
 "project_id":"SYNTHETIC_EXAMPLE","generation_id":"GEN-EXAMPLE-001",
 "jurisdiction":"RU","language":"ru","task_name":"planning","prompt_pack_version":"0.2.0",
 "generation_status":"PARTIAL",
 "patent_draft":{"document_id":"GEN-EXAMPLE-001-PATENT-DRAFT","sections":{
  "SUMMARY":section,"DETAILED_DESCRIPTION":section,"EXAMPLES":section,"CLAIMS":section
 },"export_readiness":"NOT_ASSESSED"},
 "scientific_review":{"document_id":"GEN-EXAMPLE-001-SCIENTIFIC-REVIEW","review_status":"WARNINGS",
  "summary":"Синтетический пустой пакет; не результат USP1.","issues":[],"evidence_map":[],"researcher_questions":[]},
 "claims_sidecar":sidecar,"assertion_register":[],"planning_result":None,
 "correction_result":None,"validation_summary":None,
 "retry_state":{"attempts_used":0,"max_attempts":2,"state":"IDLE","retry_after":None,"trigger_condition":None},
 "run_metadata":sample["run_metadata"]
}
Draft202012Validator(out_schema).validate(minimal_output)

manifest=load("schemas/contract_binding_manifest.json")
for item in manifest["bindings"]:
    actual=hashlib.sha256((ROOT/item["path"]).read_bytes()).hexdigest()
    assert actual==item["sha256"],"Immutable file changed: "+item["path"]

with (ROOT/"testing/behavior_test_cases_v0.2.csv").open(encoding="utf-8") as f:
    cases=list(csv.DictReader(f))
assert len(cases)==25
pipe=load("pipeline/generation_pipeline_v0.2.0.json")
assert len(pipe["steps"])==12

print("PASS: required files =",len(required))
print("PASS: JSON parsing and Draft 2020-12 schema checks")
print("PASS: self-contained Input/Output schema bindings match participant schemas exactly")
print("PASS: synthetic input, Markush handoff gates, evidence gate and output envelope")
print("PASS: immutable participant schema hashes")
with tempfile.TemporaryDirectory() as tmp:
    msg_path=Path(tmp)/"messages.json"
    run=subprocess.run(
        [sys.executable,str(ROOT/"pipeline/prompt_builder.py"),"--task","planning",
         "--input",str(ROOT/"examples/sample_input_bundle_SYNTHETIC_v0.2.json"),
         "--out",str(msg_path),"--validate"],
        capture_output=True,text=True
    )
    assert run.returncode==0, "Prompt Builder smoke test failed: "+run.stderr[-1000:]
    built=json.loads(msg_path.read_text(encoding="utf-8"))
    assert len(built)==2 and "OUTPUT_SCHEMA_JSON" in built[1]["content"]

print("PASS: behavior scenarios =",len(cases))
print("PASS: pipeline steps =",len(pipe["steps"]))
print("PASS: Prompt Builder smoke test (message construction only; no API call)")
print("LIMIT: static validation only; no LLM API calls or semantic quality test performed.")
