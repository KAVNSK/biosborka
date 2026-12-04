"""Exploratory structure–activity summaries; descriptive only, not a QSAR model."""

from __future__ import annotations

import math
from collections import defaultdict

from rdkit import Chem
from rdkit.Chem import Crippen, Descriptors, Lipinski, rdMolDescriptors


_TO_NM = {"M": 1e9, "mM": 1e6, "uM": 1e3, "µM": 1e3, "μM": 1e3, "nM": 1.0, "pM": 1e-3}


def _rank(values: list[float]) -> list[float]:
    ordered = sorted(enumerate(values), key=lambda item: item[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(ordered):
        j = i + 1
        while j < len(ordered) and ordered[j][1] == ordered[i][1]:
            j += 1
        rank = (i + 1 + j) / 2.0
        for k in range(i, j):
            ranks[ordered[k][0]] = rank
        i = j
    return ranks


def _spearman(x: list[float], y: list[float]) -> float | None:
    if len(x) != len(y) or len(x) < 3:
        return None
    rx, ry = _rank(x), _rank(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    numerator = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    dx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    dy = math.sqrt(sum((b - my) ** 2 for b in ry))
    return numerator / (dx * dy) if dx and dy else None


def _nm(row: dict) -> float | None:
    value = row.get("value")
    unit = row.get("unit")
    if value is None or unit not in _TO_NM:
        return None
    value = float(value) * _TO_NM[unit]
    return value if value > 0 else None


def _descriptors(smiles: str) -> dict | None:
    mol = Chem.MolFromSmiles(smiles or "")
    if mol is None:
        return None
    return {
        "MW": round(Descriptors.MolWt(mol), 3),
        "cLogP": round(Crippen.MolLogP(mol), 3),
        "TPSA": round(rdMolDescriptors.CalcTPSA(mol), 3),
        "HBD": int(Lipinski.NumHDonors(mol)),
        "HBA": int(Lipinski.NumHAcceptors(mol)),
        "RotB": int(Lipinski.NumRotatableBonds(mol)),
    }


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    values = sorted(values)
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2


def analyze_sar(bundle: dict) -> dict:
    data = bundle.get("scientific_data", {})
    compounds = {item["id"]: item for item in data.get("compounds", [])}
    descriptors = {cid: _descriptors(item.get("smiles") or "") for cid, item in compounds.items()}
    results = [item for item in data.get("results", []) if item.get("availability") == "PRESENT"]

    assay_summary = {}
    values_by_compound = defaultdict(dict)
    for assay_id in ("usp1_enzymatic", "cell_proliferation", "herg"):
        rows = [item for item in results if item.get("assay_id") == assay_id]
        numeric = [(item, _nm(item)) for item in rows]
        numeric = [(item, value) for item, value in numeric if value is not None]
        for item, value in numeric:
            values_by_compound[item["compound_id"]][assay_id] = value
        assay_summary[assay_id] = {
            "measured_records": len(rows),
            "numeric_records_supported_units": len(numeric),
            "median_nM": _median([value for _, value in numeric]),
            "min_nM": min((value for _, value in numeric), default=None),
            "max_nM": max((value for _, value in numeric), default=None),
            "category_counts": {category: sum(1 for item in rows if item.get("category") == category) for category in ("A", "B", "C", "OUT_OF_RANGE")},
        }

    paired = [(vals["usp1_enzymatic"], vals["cell_proliferation"], cid) for cid, vals in values_by_compound.items() if "usp1_enzymatic" in vals and "cell_proliferation" in vals]
    correlation = {
        "method": "Spearman rank correlation on log10(IC50 in nM)",
        "n_paired_compounds": len(paired),
        "rho": _spearman([math.log10(x[0]) for x in paired], [math.log10(x[1]) for x in paired]) if paired else None,
        "compound_ids_internal": [x[2] for x in paired],
        "interpretation": "Exploratory descriptive statistic only; it does not establish a mechanism or causal relationship.",
    }

    descriptor_summary = {}
    for assay_id in ("usp1_enzymatic", "cell_proliferation"):
        groups = defaultdict(list)
        for item in results:
            if item.get("assay_id") != assay_id:
                continue
            desc = descriptors.get(item.get("compound_id"))
            if desc:
                groups[item.get("category") or "UNCLASSIFIED"].append(desc)
        descriptor_summary[assay_id] = {}
        for category, rows in groups.items():
            descriptor_summary[assay_id][category] = {
                key: _median([row[key] for row in rows])
                for key in ("MW", "cLogP", "TPSA", "HBD", "HBA", "RotB")
            }
            descriptor_summary[assay_id][category]["n"] = len(rows)

    pk = defaultdict(dict)
    for item in results:
        if item.get("assay_id") == "pk_oral_rat":
            pk[item.get("compound_id")][item.get("endpoint")] = {"value": item.get("value"), "unit": item.get("unit")}

    return {
        "version": "2.2.0",
        "scope": "INTERNAL_EXPLORATORY_ONLY",
        "compound_count": len(compounds),
        "descriptor_coverage": sum(1 for value in descriptors.values() if value is not None),
        "assays": assay_summary,
        "paired_assay_correlation": correlation,
        "descriptor_medians_by_activity_category": descriptor_summary,
        "pk_profiles_internal": dict(pk),
        "limitations": [
            "No QSAR model, inferential test, dose-response refit or mechanistic conclusion is produced.",
            "Category comparisons are descriptive and depend on the organizer-supplied activity bins.",
            "Replicate-level raw data are not available in the bundle; uncertainty cannot be estimated.",
            "Small hERG and PK subsets must not be used to claim safety or clinical exposure.",
        ],
    }
