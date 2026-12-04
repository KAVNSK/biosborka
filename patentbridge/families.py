"""Split a similarity family when one compound shrinks the common ends."""

from __future__ import annotations

import sys
from pathlib import Path

from patentbridge.config import CSPE_DIR

FAMILY_THRESHOLD = 0.55
CORE_FRACTION_LIMIT = 0.5


def refine_families(molecules: list[dict], cspe_dir: Path | None = None, threshold: float = FAMILY_THRESHOLD) -> dict:
    """Cluster at 0.55, then pull out compounds and inner families that shrink the ends."""

    _FORMULAS.clear()
    _import_cspe()
    from cspe.chemistry.clustering_engine import ClusteringEngine
    from cspe.chemistry.fingerprint_engine import FingerprintEngine
    from cspe.chemistry.mcs_engine import MCSEngine
    from cspe.chemistry.similarity_engine import SimilarityEngine
    from cspe.markush import render

    indexed = [item for item in molecules if item.get("canonical_smiles")]
    if len(indexed) < 2:
        return {"models": [], "clusters": [], "mcs": []}
    fingerprints = FingerprintEngine().generate_batch([item["canonical_smiles"] for item in indexed])
    matrix = SimilarityEngine().similarity_matrix(fingerprints)
    groups = ClusteringEngine().cluster(matrix, threshold)
    pieces = []
    for indexes in groups:
        members = [indexed[index] for index in indexes]
        pieces.extend(_split_group(members, MCSEngine()))
    pieces.sort(key=lambda item: _min_number(item[0]))
    models = []
    clusters = []
    reports = []
    for number, (members, model, mcs) in enumerate(pieces, start=1):
        cluster_id = f"F{number:03d}"
        for molecule in members:
            molecule["cluster_id"] = cluster_id
        molecule_ids = [molecule["molecule_id"] for molecule in members]
        if model is None:
            status = "SINGLETON_NO_MARKUSH" if len(members) < 2 else "NO_VALID_MARKUSH"
            clusters.append(
                {
                    "cluster_id": cluster_id,
                    "molecule_ids": molecule_ids,
                    "molecule_count": len(members),
                    "status": status,
                }
            )
            if mcs is not None:
                reports.append({"cluster_id": cluster_id, **mcs})
            continue
        model = dict(model)
        model["cluster_id"] = cluster_id
        if cspe_dir is not None:
            folder = Path(cspe_dir) / "markush"
            folder.mkdir(parents=True, exist_ok=True)
            render(model, folder / f"{cluster_id}.svg")
            from patentbridge.depict import redraw_formula

            redraw_formula(model, folder / f"{cluster_id}.png")
        models.append(model)
        clusters.append(
            {
                "cluster_id": cluster_id,
                "molecule_ids": molecule_ids,
                "molecule_count": len(members),
                "status": "VALIDATED",
            }
        )
        if mcs is not None:
            reports.append({"cluster_id": cluster_id, **mcs})
    return {"models": models, "clusters": clusters, "mcs": reports}


def propose_chalcogen(models: list[dict]) -> list[dict]:
    """One temporary broad step: an oxygen already in a linker becomes sulfur, if that molecule is new."""

    from rdkit import Chem

    rows = []
    seen = set()
    for model in models:
        variants = [item.get("linker_smiles") for item in model.get("allowed_linkers") or []]
        variants += list((model.get("x_variants") or {}).values())
        variants += list((model.get("y_variants") or {}).values())
        variants += list((model.get("r_variants") or {}).values())
        known = {str(item) for item in variants if item}
        for source in list(known):
            molecule = Chem.MolFromSmiles(source)
            query = Chem.MolFromSmarts("[#8]")
            sulfur = Chem.MolFromSmiles("[S]")
            if molecule is None or query is None or sulfur is None or not molecule.HasSubstructMatch(query):
                continue
            products = Chem.ReplaceSubstructs(molecule, query, sulfur, replaceAll=False)
            for product in products:
                try:
                    Chem.SanitizeMol(product)
                    replacement = Chem.MolToSmiles(product)
                except Exception:
                    continue
                if replacement in known or replacement in seen:
                    continue
                seen.add(replacement)
                rows.append(
                    {
                        "id": f"temporary-o-to-s-{len(rows) + 1}",
                        "variant_smiles": source,
                        "class_smarts": "[#8]",
                        "replacement_smiles": [replacement],
                    }
                )
                return rows
    return rows


def _split_group(members: list[dict], mcs_engine) -> list[tuple]:
    if len(members) < 2:
        return [(members, None, None)]
    mcs = _mcs(mcs_engine, members)
    formula = _formula(members)
    fraction = (mcs or {}).get("mean_core_fraction", 0)
    if formula is not None and fraction >= CORE_FRACTION_LIMIT:
        return [(members, formula, mcs)]
    if formula is None and fraction >= CORE_FRACTION_LIMIT and _has_embedded_core(members):
        return [(members, None, mcs)]
    base = _constant(formula)
    breakers = []
    for index, member in enumerate(members):
        rest = members[:index] + members[index + 1 :]
        other = _formula(rest)
        if other is None:
            continue
        if formula is None or _constant(other) > base:
            breakers.append((member, other))
    if not breakers:
        return [(members, formula, mcs)]
    breakers.sort(key=lambda item: _constant(item[1]), reverse=True)
    best_rest = _constant(breakers[0][1])
    breakers = [member for member, other in breakers if _constant(other) == best_rest]
    best = None
    for breaker in breakers:
        only = [item for item in members if item is not breaker]
        only_formula = _formula(only)
        only_constant = _constant(only_formula) if only_formula is not None else -1
        for partner in members:
            if partner is breaker:
                continue
            pair = [breaker, partner]
            pair_formula = _formula(pair)
            if pair_formula is None or _constant(pair_formula) <= best_rest:
                continue
            rest = [item for item in members if item not in pair]
            rest_formula = _formula(rest) if len(rest) >= 2 else None
            rest_constant = _constant(rest_formula) if rest_formula is not None else -1
            if rest_constant < only_constant:
                continue
            score = (_constant(pair_formula), rest_constant)
            if best is None or score > best[0]:
                best = (score, pair, pair_formula, rest)
    if best is not None:
        _, pair, _pair_formula, rest = best
        pieces = _split_group(pair, mcs_engine)
        if len(rest) >= 2:
            pieces.extend(_split_group(rest, mcs_engine))
        else:
            pieces.extend(( [item], None, None) for item in rest)
        return pieces
    rest = [item for item in members if item not in breakers]
    pieces = _split_group(rest, mcs_engine) if len(rest) >= 2 else [([item], None, None) for item in rest]
    pieces.extend(([item], None, None) for item in breakers)
    return pieces


_FORMULAS: dict[tuple, dict | None] = {}


def _formula(members: list[dict]) -> dict | None:
    key = tuple(sorted(item["molecule_id"] for item in members))
    if key in _FORMULAS:
        return _FORMULAS[key]
    if len(members) < 2:
        _FORMULAS[key] = None
        return None
    from cspe.markush import candidates, select

    chosen, _evaluations = select(candidates(key[0], members), members)
    _FORMULAS[key] = chosen
    return chosen


def _has_embedded_core(members: list[dict]) -> bool:
    """True when one whole molecule sits inside every other, so the spare R-group step can run."""

    from rdkit import Chem

    parsed = []
    for member in members:
        molecule = Chem.MolFromSmiles(member.get("canonical_smiles") or "")
        if molecule is None:
            return False
        parsed.append(molecule)
    for index, core in enumerate(parsed):
        if all(other.HasSubstructMatch(core) for other_index, other in enumerate(parsed) if other_index != index):
            return True
    return False


def _constant(model: dict | None) -> int:
    if not model:
        return -1
    from rdkit import Chem

    total = 0
    for key in ("fragment_a", "fragment_b", "fragment_c"):
        smiles = model.get(key)
        if not smiles:
            continue
        molecule = Chem.MolFromSmiles(smiles)
        if molecule is not None:
            total += molecule.GetNumHeavyAtoms()
    return total


def _mcs(engine, members: list[dict]) -> dict | None:
    try:
        return engine.find([item["canonical_smiles"] for item in members])
    except Exception:
        return None


def _min_number(members: list[dict]) -> tuple:
    numbers = [_number(item) for item in members]
    known = [number for number in numbers if number is not None]
    return (min(known) if known else 10**6, len(members))


def _number(molecule: dict) -> int | None:
    for source in molecule.get("sources") or []:
        raw = ((source.get("metadata") or {}).get("original_properties") or {}).get("Compound_No")
        if raw is not None and str(raw).strip().isdigit():
            return int(str(raw).strip())
    return None


def _import_cspe() -> None:
    if str(CSPE_DIR) not in sys.path:
        sys.path.insert(0, str(CSPE_DIR))
