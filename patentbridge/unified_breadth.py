"""Build bounded medium and broad Markush models from an exact unified model."""

import argparse
from copy import deepcopy
from itertools import combinations, product
import json
from math import prod
from pathlib import Path

from rdkit import Chem

from patentbridge.unified_markush import canonical, common_highlights, render_narrow_sheet

MAX_COMBINATIONS = 100_000
ALKYL_CLASS = {
    "id": "terminal-aromatic-N-alkyl",
    "description": "Unlabelled acyclic saturated C1–C3 alkyl on terminal aromatic N",
    "observed_group_sizes": [1, 2, 3],
    "replacement_smiles": "CCC[*:99]",
}
HALOGEN_CLASS = {
    "id": "terminal-fluoro-chloro-to-bromo",
    "description": "Bromine at a terminal halogen site, with F and Cl observed in that position",
    "observed_elements": ["F", "Cl"],
    "replacement_element": "Br",
}


def build_graph(slots, row):
    parts = [slot["variants"][key]["smiles"] for slot, key in zip(slots, row)]
    mol = Chem.molzip(Chem.MolFromSmiles(".".join(parts)))
    Chem.SanitizeMol(mol)
    if any(atom.GetAtomicNum() == 0 for atom in mol.GetAtoms()):
        raise ValueError(f"Unpaired attachment port in {row}")
    return canonical(Chem.RemoveHs(mol))


def n_alkyl_variants(smiles, rule):
    """Replace only the attached unlabelled alkyl branch, preserving the ring and ports."""
    mol = Chem.MolFromSmiles(smiles)
    if sum(bool(a.GetAtomMapNum()) for a in mol.GetAtoms()) != 1:
        return []
    results = set()
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() != 7 or not atom.GetIsAromatic():
            continue
        for bond in atom.GetBonds():
            if bond.IsInRing() or bond.GetBondType() != Chem.BondType.SINGLE:
                continue
            cut = Chem.FragmentOnBonds(mol, [bond.GetIdx()], dummyLabels=[(99, 99)])
            for a in cut.GetAtoms():
                if a.GetAtomicNum() == 0 and a.GetIsotope() == 99:
                    a.SetAtomMapNum(99)
                    a.SetIsotope(0)
            parts = Chem.GetMolFrags(cut, asMols=True)
            if len(parts) != 2:
                continue
            ring = next((p for p in parts if any(a.GetAtomMapNum() not in (0, 99) for a in p.GetAtoms())), None)
            if ring is None:
                continue
            branch = next(p for p in parts if p is not ring)
            atoms = [a for a in branch.GetAtoms() if a.GetAtomicNum()]
            if len(atoms) not in rule["observed_group_sizes"]:
                continue
            if any(a.GetAtomicNum() != 6 or a.IsInRing() or a.GetIsotope() or a.GetFormalCharge() for a in atoms):
                continue
            if any(b.GetBondType() != Chem.BondType.SINGLE for b in branch.GetBonds()):
                continue
            for a in ring.GetAtoms():
                if a.GetAtomMapNum() not in (0, 99):
                    a.SetIsotope(a.GetAtomMapNum())
                    a.SetAtomMapNum(0)
            combined = Chem.MolFromSmiles(canonical(ring) + "." + rule["replacement_smiles"])
            replacement = Chem.molzip(combined)
            for a in replacement.GetAtoms():
                if a.GetAtomicNum() == 0:
                    a.SetAtomMapNum(a.GetIsotope())
                    a.SetIsotope(0)
            Chem.SanitizeMol(replacement)
            results.add(canonical(replacement))
    return sorted(results - {smiles})


def halogen_sites(smiles):
    mol = Chem.MolFromSmiles(smiles)
    return mol, [a.GetIdx() for a in mol.GetAtoms()
                 if a.GetSymbol() in HALOGEN_CLASS["observed_elements"] and not a.GetIsotope()
                 and a.GetDegree() == 1 and (a.GetNeighbors()[0].GetIsAromatic()
                                               or a.GetNeighbors()[0].GetAtomMapNum())]


def halogen_variants(smiles):
    mol, sites = halogen_sites(smiles)
    if len(sites) != 1:
        return []
    mol.GetAtomWithIdx(sites[0]).SetAtomicNum(Chem.GetPeriodicTable().GetAtomicNumber(HALOGEN_CLASS["replacement_element"]))
    return [canonical(mol)]


def derive(narrow):
    if narrow["status"] != "EXACT_SHARED_TEMPLATE":
        raise ValueError("A verified common narrow formula is required")
    middle = deepcopy(narrow)
    slots, allowed = middle["positions"], middle["allowed"]
    observed = {build_graph(slots, row) for row in allowed.values()}
    if len(allowed) != narrow["coverage"]:
        raise ValueError("Narrow coverage and source rows disagree")
    sources = {tuple(row) for row in allowed.values()}
    variants = [tuple(slot["variants"]) for slot in slots]
    if prod(map(len, variants)) > MAX_COMBINATIONS:
        raise ValueError("Pairwise enumeration exceeds the configured candidate limit")
    pairs = {(i, j): {(row[i], row[j]) for row in sources} for i, j in combinations(range(len(slots)), 2)}
    medium_new = {}
    seen = set(observed)
    for row in product(*variants):
        if row in sources or not all((row[i], row[j]) in accepted for (i, j), accepted in pairs.items()):
            continue
        graph = build_graph(slots, row)
        if graph in seen:
            continue
        key = f"M{len(medium_new) + 1:02}"
        allowed[key] = row
        medium_new[key] = {"smiles": graph, "status": "HYPOTHETICAL"}
        seen.add(graph)
    middle["hypotheses"] = medium_new

    broad = deepcopy(middle)
    slots = broad["positions"]
    broad_new = {}
    halogen_positions = set()
    for i, slot in enumerate(slots):
        observed_halogen = set()
        for item in slot["variants"].values():
            mol, sites = halogen_sites(item["smiles"])
            observed_halogen.update(mol.GetAtomWithIdx(index).GetSymbol() for index in sites)
        if observed_halogen == set(HALOGEN_CLASS["observed_elements"]):
            halogen_positions.add(i)
    for source_id, observed_row in narrow["allowed"].items():
        for i, (slot, source_variant) in enumerate(zip(slots, observed_row)):
            if len(narrow["positions"][i]["variants"]) < 2:
                continue
            source_smiles = slot["variants"][source_variant]["smiles"]
            proposals = [(value, ALKYL_CLASS["id"]) for value in n_alkyl_variants(source_smiles, ALKYL_CLASS)]
            if i in halogen_positions:
                proposals.extend((value, HALOGEN_CLASS["id"]) for value in halogen_variants(source_smiles))
            for replacement, class_id in proposals:
                existing = next((key for key, item in slot["variants"].items() if item["smiles"] == replacement), None)
                key = existing or f"P{slot['position']}.B{len(slot['variants']) + 1}"
                slot["variants"].setdefault(key, {"smiles": replacement, "conserved_atoms": []})
                row = list(observed_row)
                row[i] = key
                graph = build_graph(slots, row)
                if graph in seen:
                    if not existing:
                        del slot["variants"][key]
                    continue
                hypothesis = f"B{len(broad_new) + 1:02}"
                seen.add(graph)
                broad["allowed"][hypothesis] = row
                broad_new[hypothesis] = {"smiles": graph, "source_id": source_id,
                                         "class_id": class_id, "status": "HYPOTHETICAL"}
    for slot in slots:
        values = tuple(item["smiles"] for item in slot["variants"].values())
        common = common_highlights(values)
        for item in slot["variants"].values():
            item["conserved_atoms"] = common[item["smiles"]]
    broad["hypotheses"].update(broad_new)
    broad["classes"] = [ALKYL_CLASS, HALOGEN_CLASS]
    for model in (middle, broad):
        if not observed <= {build_graph(model["positions"], row) for row in model["allowed"].values()}:
            raise ValueError("Expansion lost an observed structure")
    return middle, broad


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("narrow", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("label")
    args = parser.parse_args()
    families = json.loads(args.narrow.read_text(encoding="utf-8"))["families"]
    if len(families) != 1:
        raise ValueError("Expected one unified narrow formula")
    args.output.mkdir(parents=True, exist_ok=True)
    for slug, title, model in zip(("medium", "broad"), ("Средняя", "Широкая"), derive(families[0])):
        target = args.output / f"{args.narrow.stem}_{slug}"
        target.with_suffix(".json").write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")
        render_narrow_sheet(target.with_suffix(".png"), args.label, model, title)
        print(slug, "observed", model["coverage"], "hypotheses", len(model["hypotheses"]))


if __name__ == "__main__":
    main()
