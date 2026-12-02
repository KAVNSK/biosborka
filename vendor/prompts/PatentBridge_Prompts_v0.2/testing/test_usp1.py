"""Регрессия на частичном USP1. Запуск из любой директории: python testing/test_usp1.py."""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
from prompt_builder import build
from validate_bundle import validate_bundle

bundle = json.loads((ROOT / "examples/usp1_partial_input.json").read_text(encoding="utf-8"))
assert validate_bundle(bundle, ROOT) == []
data = bundle["scientific_data"]
assert [len(data[key]) for key in ("compounds", "assays", "results")] == [5, 2, 7]
assert data["syntheses"] == [] and bundle["markush_handoff"] is None
rel, = bundle["unresolved_relationships"]
assert json.loads(rel["raw_reference"])["compound_id"] is None
assert rel["relationship_status"] == "UNRESOLVED" and not rel["candidate_entity_ids"]
assert len(build("planning", bundle, ROOT)) == 2
for field, value in (("source_id", "absent"), ("evidence_ids", ["absent"]), ("candidate_entity_ids", ["absent"])):
    invalid = copy.deepcopy(bundle)
    invalid["unresolved_relationships"][0][field] = value
    assert validate_bundle(invalid, ROOT), field
invalid = copy.deepcopy(bundle)
invalid["unresolved_links"] = invalid.pop("unresolved_relationships")
assert validate_bundle(invalid, ROOT)
print("PASS: USP1 input, planning messages, staged synthesis and invalid references.")
