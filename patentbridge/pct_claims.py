"""English PCT draft from the verified unified narrow chemical model."""

from __future__ import annotations

from rdkit import Chem

from patentbridge.unified_breadth import build_graph
from patentbridge.unified_markush import canonical


def _fragment_ports(smiles: str) -> frozenset[int]:
    mol = Chem.MolFromSmiles(smiles)
    if mol is None or len(Chem.GetMolFrags(mol)) != 1:
        raise ValueError("A claim fragment must be a single connected graph.")
    ports = set()
    for atom in mol.GetAtoms():
        number = atom.GetAtomMapNum()
        if atom.GetAtomicNum():
            if number:
                raise ValueError("Only attachment points may carry atom map numbers.")
            continue
        if not number or number in ports or atom.GetDegree() != 1 or atom.GetBonds()[0].GetBondType() != Chem.BondType.SINGLE:
            raise ValueError("Attachment points must be unique, numbered and single bonded.")
        ports.add(number)
    return frozenset(ports)


def _linear_ports(positions: list[dict]) -> None:
    by_port = {}
    for i, position in enumerate(positions):
        definitions = position["variants"].values()
        port_sets = {_fragment_ports(variant["smiles"]) for variant in definitions}
        if len(port_sets) != 1:
            raise ValueError("All variants at a position must have identical attachment points.")
        for number in port_sets.pop():
            by_port.setdefault(number, []).append(i)
    if sorted(by_port.values()) != [[i, i + 1] for i in range(len(positions) - 1)]:
        raise ValueError("Attachment points do not describe the stated linear sequence.")


def build_pct_claims(unified: dict, bundle: dict) -> dict:
    report = {"profile": "PCT_EN", "status": "BLOCKED", "export_ready": False,
              "claims": [], "checks": {}, "structural_scope": {}, "errors": []}
    if unified.get("status") != "EXACT_SHARED_TEMPLATE":
        report["errors"].append("A verified unified narrow Markush model is required.")
        return report

    positions = unified.get("positions") or []
    rows = list((unified.get("allowed") or {}).values())
    data = bundle.get("scientific_data", {})
    compounds = data.get("compounds") or []
    evidence = {row["id"]: row for row in data.get("evidence") or []}
    source_by_graph = {}
    for compound in compounds:
        smiles = compound.get("smiles")
        molecule = Chem.MolFromSmiles(smiles) if smiles else None
        references = compound.get("evidence_ids") or []
        graph = canonical(Chem.RemoveHs(molecule)) if molecule is not None else None
        matching_structure = False
        for ref in references:
            record = evidence.get(ref, {})
            if record.get("kind") != "REPORTED_STRUCTURE":
                continue
            given = Chem.MolFromSmiles(record.get("original_text") or "")
            if given is not None and given.GetNumAtoms() and canonical(Chem.RemoveHs(given)) == graph:
                matching_structure = True
                break
        if graph and matching_structure and set(references) <= evidence.keys():
            source_by_graph.setdefault(graph, []).append(compound)
        elif smiles:
            report["errors"].append(f"Input structure {compound['id']} lacks valid evidence or a readable graph.")

    allowed = []
    seen = set()
    labels = [f"P{i}" for i in range(1, len(positions) + 1)]
    if not positions or not rows or [p.get("position") for p in positions] != list(range(1, len(positions) + 1)):
        report["errors"].append("The formula has missing or unordered position definitions.")
        return report
    try:
        _linear_ports(positions)
    except (RuntimeError, ValueError, KeyError, TypeError) as exc:
        report["errors"].append(f"Invalid fragment or attachment point definition: {exc}")
        report["checks"]["positions_and_options"] = "FAIL"
        return report
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != len(positions) or any(
                not isinstance(key, str) or not key.startswith(label + ".") or key not in slot.get("variants", {})
                for label, slot, key in zip(labels, positions, row)):
            report["errors"].append("A permitted row refers to an undefined fragment.")
            continue
        try:
            graph = build_graph(positions, row)
        except (RuntimeError, ValueError, TypeError) as exc:
            report["errors"].append(f"Cannot reconstruct a permitted row: {exc}")
            continue
        supporting = source_by_graph.get(graph)
        if not supporting:
            report["errors"].append("A permitted row lacks a supporting source compound.")
            continue
        if graph in seen:
            continue
        seen.add(graph)
        allowed.append({
            "fragments": row,
            "row": len(allowed) + 1,
            "compound_ids": sorted({c["id"] for c in supporting}),
            "evidence_ids": sorted({e for c in supporting for e in c["evidence_ids"]}),
        })
    if seen != set(source_by_graph) or len(seen) != unified.get("coverage"):
        report["errors"].append("The claim scope does not exactly match the supported input structures.")
    report["checks"] = {
        "positions_and_options": "FAIL" if any("fragment" in e or "position" in e for e in report["errors"]) else "PASS",
        "exact_structural_scope_and_evidence": "PASS" if not report["errors"] else "FAIL",
        "supported_unique_graphs": len(seen),
        "novelty_inventive_step_and_unity": "HUMAN_REVIEW_REQUIRED",
    }
    if report["errors"]:
        return report

    sequence = "–".join(labels)
    text = (
        f"1. A compound of Formula (I): {sequence}, in which each position is a fragment "
        "defined in the fragment table of this claim, atoms at matching numbered attachment points "
        "are connected by a single bond, and the complete ordered combination of fragments "
        "is one of the combinations listed in the combination table of this claim."
    )
    report["status"] = "REVIEW_REQUIRED"
    claims = [{"number": 1, "type": "COMPOUND_GENUS", "depends_on": [], "text": text}]
    syntheses = {item["compound_id"] for item in data.get("syntheses", []) if item.get("procedure")}
    measured = {item["compound_id"] for item in data.get("results", [])
                if item.get("assay_id") == "usp1_enzymatic" and item.get("availability") == "PRESENT"}
    preferred = [entry for entry in allowed if set(entry["compound_ids"]) & syntheses & measured]
    for entry in (preferred or allowed[:1])[:3] if len(allowed) > 1 else []:
        number = len(claims) + 1
        combination = " / ".join(entry["fragments"])
        claims.append({
            "number": number, "type": "COMPOUND_SPECIFIC", "depends_on": [1],
            "text": f"{number}. The compound of claim 1, wherein the complete ordered combination of fragments is {combination}.",
            "structural_scope": entry,
        })
    if preferred and len(claims) > 1:
        _add_project_proposals(claims, evidence, preferred[0])
    report["checks"]["numbering_and_dependencies"] = "PASS"
    report["claims"] = claims
    report["structural_scope"] = {"formula": "I", "positions": positions, "allowed": allowed}
    return report


def _add_project_proposals(claims, evidence, example):
    brief = evidence.get("E-PROJECT-BRIEF", {})
    brief_text = (brief.get("original_text") or "").lower()
    if "компози" in brief_text:
        number = len(claims) + 1
        claims.append({
            "number": number, "type": "COMPOSITION", "depends_on": [],
            "text": f"{number}. A pharmaceutical composition comprising a compound as defined in claim 2 and a pharmaceutically acceptable carrier.",
            "claim_references": [2], "proposal_only": True, "evidence_ids": ["E-PROJECT-BRIEF", *example["evidence_ids"]],
        })
    if "онколог" in brief_text and "репарац" in brief_text:
        number = len(claims) + 1
        claims.append({
            "number": number, "type": "THERAPEUTIC_USE", "depends_on": [],
            "text": f"{number}. A compound as defined in claim 2 for use in treating a cancer associated with impaired DNA repair.",
            "claim_references": [2], "proposal_only": True, "evidence_ids": ["E-PROJECT-BRIEF", *example["evidence_ids"]],
        })
