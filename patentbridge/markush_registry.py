"""Three Markush slots. Narrow is exact. Balanced expands observed variants. Broad reads a class file."""

from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path
from typing import Protocol

from patentbridge.config import CSPE_DIR

CORE_FRACTION_LIMIT = 0.5
CLASSES_PATH = Path(__file__).resolve().parent / "data" / "markush_classes.json"


class MarkushModule(Protocol):
    slot: str

    def build(self, models: list[dict], molecules: list[dict]) -> dict:
        ...


class ConservativeMarkush:
    slot = "conservative"

    def build(self, models: list[dict], molecules: list[dict]) -> dict:
        by_mol = {item["molecule_id"]: item for item in molecules}
        accepted = []
        for model in models:
            validation = model.get("validation") or {}
            if not validation.get("exact_set_match"):
                continue
            if validation.get("missing_molecules") or validation.get("extra_molecules"):
                continue
            if validation.get("provenance_errors"):
                continue
            covered = _covered_ids(model, by_mol)
            accepted.append(_copy_model(model, self.slot, covered, validation))
        report = {"slot": self.slot, "status": "ready" if accepted else "no_validated_model", "models": accepted}
        if not accepted:
            report["message"] = "Узкая формула не получена: ни одна модель не прошла точную проверку."
        return report


class BalancedMarkush:
    slot = "balanced"

    def build(self, models: list[dict], molecules: list[dict], mcs_report=None, accepted=None, clusters=None) -> dict:
        by_mol = {item["molecule_id"]: item for item in molecules}
        source = accepted if accepted is not None else ConservativeMarkush().build(models, molecules)["models"]
        validator = _validator()
        built = []
        for model in source:
            built.append(_expand_observed(model, by_mol, validator))
        covered = {item["cluster_id"] for item in source}
        refusals = _core_refusals(mcs_report or [], covered)
        refusals.extend(_uncovered_clusters(clusters or [], covered, refusals))
        return {
            "slot": self.slot,
            "status": "ready" if built else "no_validated_model",
            "models": built,
            "refusals": refusals,
            "breadth_gain": sum(item["breadth_gain"] for item in built),
        }


class BroadMarkush:
    slot = "broad"

    def build(self, balanced: dict | list | None = None, molecules: list[dict] | None = None, classes_path: Path | None = None) -> dict:
        report = balanced if isinstance(balanced, dict) else {}
        expansions = _load_expansions(classes_path or CLASSES_PATH)
        if not expansions:
            return {
                "slot": self.slot,
                "status": "module_not_connected",
                "models": [],
                "message": "Файл классов пуст или отсутствует. Широкая формула не строится.",
            }
        models = []
        rejected = []
        validator = _validator()
        for model in report.get("models") or []:
            applied, skipped = _apply_classes(model, expansions, validator)
            models.append(applied)
            rejected.extend(skipped)
        if not models:
            return {
                "slot": self.slot,
                "status": "module_not_connected",
                "models": [],
                "rejected": rejected,
                "message": "Нет принятой средней формулы, к которой можно применить классы.",
            }
        return {"slot": self.slot, "status": "ready", "models": models, "rejected": rejected}


def registry() -> list:
    return [ConservativeMarkush(), BalancedMarkush(), BroadMarkush()]


def build_slots(models: list[dict], molecules: list[dict], mcs_report=None, classes_path: Path | None = None, clusters=None) -> list[dict]:
    models = list(models) + _recover_observed(molecules, mcs_report, models)
    conservative = ConservativeMarkush().build(models, molecules)
    balanced = BalancedMarkush().build(
        models, molecules, mcs_report=mcs_report, accepted=conservative["models"], clusters=clusters
    )
    broad = BroadMarkush().build(balanced, classes_path=classes_path)
    return [conservative, balanced, broad]


def _expand_observed(model: dict, by_mol: dict, validator) -> dict:
    observed = set()
    for mol_id in model.get("source_molecules") or []:
        molecule = by_mol.get(mol_id)
        if molecule is None:
            continue
        observed.add(validator.canonicalize(molecule["canonical_smiles"]))
    hypothetical = []
    seen = set()
    discarded = 0
    for choice in _product(model):
        try:
            smiles = validator.reconstruct(_fragments(model, choice))
        except Exception:
            discarded += 1
            continue
        if smiles in observed:
            seen.add(smiles)
        elif smiles not in {item["smiles"] for item in hypothetical}:
            hypothetical.append({"smiles": smiles, "choice": choice, "kind": "HYPOTHETICAL"})
    missing = sorted(observed - seen)
    return {
        "id": model["id"],
        "cluster_id": model.get("cluster_id"),
        "slot": "balanced",
        "strategy": model.get("strategy"),
        "covered_compound_ids": list(model.get("covered_compound_ids") or []),
        "observed_count": len(seen),
        "missing_observed": missing,
        "hypothetical": hypothetical,
        "breadth_gain": len(hypothetical),
        "discarded": discarded,
        "fragment_a": model.get("fragment_a"),
        "fragment_b": model.get("fragment_b"),
        "fragment_c": model.get("fragment_c"),
        "x_variants": model.get("x_variants") or {},
        "y_variants": model.get("y_variants") or {},
        "r_variants": model.get("r_variants") or {},
        "allowed_linkers": model.get("allowed_linkers") or [],
        "source_molecules": model.get("source_molecules") or [],
    }


def _recover_observed(molecules: list[dict], mcs_report, existing: list[dict]) -> list[dict]:
    """When the common core is large and CSPE found no cut, keep only the R groups that are really there.

    One of the molecules may be the core itself, with hydrogen where the others have a substituent.
    The formula is accepted only if every member is rebuilt and nothing else appears.
    """

    covered = {item.get("cluster_id") for item in existing}
    grouped: dict[str, list[dict]] = {}
    for molecule in molecules:
        cluster_id = molecule.get("cluster_id")
        if cluster_id:
            grouped.setdefault(cluster_id, []).append(molecule)
    mcs_by = {row.get("cluster_id"): row for row in mcs_report or []}
    recovered = []
    for cluster_id, group in grouped.items():
        if cluster_id in covered or len(group) < 2:
            continue
        row = mcs_by.get(cluster_id) or {}
        fraction = row.get("mean_core_fraction")
        if fraction is None or fraction < CORE_FRACTION_LIMIT:
            continue
        if row.get("substructure_coverage") not in (None, 1, 1.0):
            continue
        model = _rgroup_model(cluster_id, group)
        if model is not None:
            recovered.append(model)
    return recovered


def _rgroup_model(cluster_id: str, group: list[dict]) -> dict | None:
    from rdkit import Chem
    from rdkit.Chem import rdRGroupDecomposition

    parsed = []
    for molecule in group:
        mol = Chem.MolFromSmiles(molecule.get("canonical_smiles") or "")
        if mol is None:
            return None
        parsed.append(mol)
    core = _smallest_common_core(parsed)
    if core is None:
        return None
    points = _attachment_points(core, parsed)
    if not points:
        return None
    editable = Chem.RWMol(core)
    for number, atom_index in enumerate(points, start=1):
        dummy = Chem.Atom(0)
        dummy.SetAtomMapNum(number)
        dummy_index = editable.AddAtom(dummy)
        editable.AddBond(atom_index, dummy_index, Chem.BondType.SINGLE)
    try:
        core_smiles = Chem.MolToSmiles(editable)
        core_mol = Chem.MolFromSmiles(core_smiles)
    except Exception:
        return None
    if core_mol is None:
        return None
    try:
        rows, failed = rdRGroupDecomposition.RGroupDecompose([core_mol], parsed, asSmiles=True)
    except Exception:
        return None
    if failed or len(rows) != len(parsed):
        return None
    validator = _validator()
    variants = {}
    rebuilt = []
    for row in rows:
        pieces = []
        for number in range(1, len(points) + 1):
            piece = row.get(f"R{number}")
            if not piece:
                return None
            pieces.append(piece)
        variant = ".".join(pieces)
        try:
            smiles = validator.reconstruct([core_smiles, variant])
        except Exception:
            return None
        rebuilt.append(smiles)
        if variant not in variants.values():
            variants[f"R{len(variants) + 1}"] = variant
    observed = set()
    for molecule in group:
        try:
            observed.add(validator.canonicalize(molecule["canonical_smiles"]))
        except Exception:
            return None
    if set(rebuilt) != observed:
        return None
    return {
        "cluster_id": cluster_id,
        "strategy": "OBSERVED_RGROUP",
        "fragment_a": core_smiles,
        "r_variants": variants,
        "source_molecules": [molecule["molecule_id"] for molecule in group],
        "visualization_smiles": core_smiles,
        "validation": {
            "exact_set_match": True,
            "missing_molecules": [],
            "extra_molecules": [],
            "provenance_errors": [],
        },
    }


def _smallest_common_core(mols: list) -> object | None:
    from rdkit import Chem

    for index in sorted(range(len(mols)), key=lambda item: mols[item].GetNumHeavyAtoms()):
        core = mols[index]
        if all(mol.HasSubstructMatch(core) for mol in mols):
            return Chem.Mol(core)
    return None


def _attachment_points(core, mols: list) -> list[int]:
    points = []
    for core_index in range(core.GetNumAtoms()):
        for mol in mols:
            match = mol.GetSubstructMatch(core)
            if len(match) != core.GetNumAtoms():
                return []
            outside = [neighbor for neighbor in mol.GetAtomWithIdx(match[core_index]).GetNeighbors() if neighbor.GetIdx() not in match]
            if outside:
                points.append(core_index)
                break
    return points


def _core_refusals(mcs_report: list[dict], covered_clusters: set[str]) -> list[dict]:
    refusals = []
    for row in mcs_report:
        cluster_id = row.get("cluster_id")
        if cluster_id in covered_clusters:
            continue
        fraction = row.get("mean_core_fraction")
        if fraction is None or fraction < CORE_FRACTION_LIMIT:
            refusals.append(
                {
                    "cluster_id": cluster_id,
                    "status": "core_too_small",
                    "mcs_atoms": row.get("mcs_atoms"),
                    "mean_core_fraction": fraction,
                    "threshold": CORE_FRACTION_LIMIT,
                    "manual_substituents": False,
                }
            )
    return refusals


def _uncovered_clusters(clusters: list[dict], covered: set[str], already: list[dict]) -> list[dict]:
    seen = {item.get("cluster_id") for item in already}
    refusals = []
    for cluster in clusters:
        cluster_id = cluster.get("cluster_id")
        if not cluster_id or cluster_id in covered or cluster_id in seen:
            continue
        count = cluster.get("molecule_count")
        status = cluster.get("status") or ""
        if status == "SINGLETON_NO_MARKUSH" or count == 1:
            kind = "singleton"
        else:
            kind = "no_valid_markush"
        refusals.append(
            {
                "cluster_id": cluster_id,
                "status": kind,
                "molecule_count": count,
                "manual_substituents": False,
            }
        )
    return refusals


def _apply_classes(model: dict, expansions: list[dict], validator) -> tuple[dict, list[dict]]:
    hypothetical = []
    rejected = []
    for row in expansions:
        source = row.get("variant_smiles")
        smarts = row.get("class_smarts")
        replacements = row.get("replacement_smiles") or []
        if not source or not smarts or not _matches(source, smarts):
            rejected.append({"id": row.get("id"), "reason": "source_not_in_class"})
            continue
        if not _known_variant(model, source):
            rejected.append({"id": row.get("id"), "reason": "variant_not_in_balanced_model"})
            continue
        source_maps = _map_numbers(source)
        baseline = set()
        for choice in _product(model):
            try:
                baseline.add(validator.reconstruct(_fragments(model, choice)))
            except Exception:
                continue
        for replacement in replacements:
            if not _matches(replacement, smarts) or _map_numbers(replacement) != source_maps:
                rejected.append({"id": row.get("id"), "reason": "replacement_rejected", "smiles": replacement})
                continue
            updated = _with_replacement(model, source, replacement)
            for choice in _product(model):
                if source not in _choice_smiles(model, choice):
                    continue
                patched = dict(choice)
                if patched.get("linker") == source:
                    patched["linker"] = replacement
                try:
                    smiles = validator.reconstruct(_fragments(updated, patched))
                except Exception:
                    rejected.append({"id": row.get("id"), "reason": "reconstruct_failed", "smiles": replacement})
                    continue
                if smiles in baseline:
                    continue
                hypothetical.append(
                    {
                        "smiles": smiles,
                        "choice": choice,
                        "kind": "HYPOTHETICAL",
                        "class_id": row.get("id"),
                    }
                )
    unique = []
    seen = set()
    for item in hypothetical:
        if item["smiles"] in seen:
            continue
        seen.add(item["smiles"])
        unique.append(item)
    applied = {
        "id": model["id"],
        "cluster_id": model.get("cluster_id"),
        "slot": "broad",
        "covered_compound_ids": list(model.get("covered_compound_ids") or []),
        "hypothetical": unique,
        "approval": "DRAFT",
    }
    return applied, rejected


def _product(model: dict) -> list[dict]:
    strategy = model.get("strategy")
    if strategy == "OBSERVED_RGROUP":
        return [{"r": key} for key in model.get("r_variants") or {}]
    if strategy == "VARIABLE_LINKER":
        return [{"linker": item["linker_smiles"]} for item in model.get("allowed_linkers") or []]
    if strategy == "MULTI_REGION":
        axes = [("x", list((model.get("x_variants") or {}))), ("r", list((model.get("r_variants") or {})))]
    elif strategy == "RECURSIVE_MULTI_REGION":
        axes = [("x", list((model.get("x_variants") or {}))), ("y", list((model.get("y_variants") or {})))]
    else:
        return []
    keys = [name for name, _values in axes]
    values = [ids for _name, ids in axes]
    if not values or any(not axis for axis in values):
        return []
    return [dict(zip(keys, combo)) for combo in itertools.product(*values)]


def _fragments(model: dict, choice: dict) -> list[str]:
    strategy = model.get("strategy")
    if strategy == "OBSERVED_RGROUP":
        return [model["fragment_a"], model["r_variants"][choice["r"]]]
    if strategy == "VARIABLE_LINKER":
        return [model["fragment_a"], choice["linker"], model["fragment_b"]]
    if strategy == "MULTI_REGION":
        return [
            model["fragment_a"],
            model["x_variants"][choice["x"]],
            model["fragment_b"],
            model["r_variants"][choice["r"]],
        ]
    return [
        model["fragment_a"],
        model["x_variants"][choice["x"]],
        model["fragment_b"],
        model["y_variants"][choice["y"]],
        model["fragment_c"],
    ]


def _choice_smiles(model: dict, choice: dict) -> list[str]:
    if "linker" in choice:
        return [choice["linker"]]
    smiles = []
    if "x" in choice:
        smiles.append(model["x_variants"][choice["x"]])
    if "y" in choice:
        smiles.append(model["y_variants"][choice["y"]])
    if "r" in choice:
        smiles.append(model["r_variants"][choice["r"]])
    return smiles


def _with_replacement(model: dict, source: str, replacement: str) -> dict:
    updated = dict(model)
    for key in ("x_variants", "y_variants", "r_variants"):
        table = dict(updated.get(key) or {})
        for variant_id, smiles in list(table.items()):
            if smiles == source:
                table[variant_id] = replacement
        updated[key] = table
    linkers = []
    for item in updated.get("allowed_linkers") or []:
        copied = dict(item)
        if copied.get("linker_smiles") == source:
            copied["linker_smiles"] = replacement
        linkers.append(copied)
    updated["allowed_linkers"] = linkers
    return updated


def _known_variant(model: dict, smiles: str) -> bool:
    pools = [model.get("x_variants") or {}, model.get("y_variants") or {}, model.get("r_variants") or {}]
    if smiles in {value for pool in pools for value in pool.values()}:
        return True
    return any(item.get("linker_smiles") == smiles for item in model.get("allowed_linkers") or [])


def _matches(smiles: str, smarts: str) -> bool:
    from rdkit import Chem

    molecule = Chem.MolFromSmiles(smiles)
    query = Chem.MolFromSmarts(smarts)
    if molecule is None or query is None:
        return False
    return molecule.HasSubstructMatch(query)


def _map_numbers(smiles: str) -> tuple:
    from rdkit import Chem

    molecule = Chem.MolFromSmiles(smiles)
    if molecule is None:
        return tuple()
    return tuple(sorted(atom.GetAtomMapNum() for atom in molecule.GetAtoms() if atom.GetAtomMapNum()))


def check_class_rows(rows: list[dict]) -> str | None:
    """Refuse a class row before chemistry starts. The live class file is not involved."""

    from rdkit import Chem

    for index, row in enumerate(rows, start=1):
        variant = str(row.get("variant_smiles") or "").strip()
        smarts = str(row.get("class_smarts") or "").strip()
        replacements = [str(item).strip() for item in row.get("replacement_smiles") or [] if str(item).strip()]
        if not variant and not smarts and not replacements:
            continue
        if not variant or not smarts or not replacements:
            return f"Строка {index}: нужны заместитель, класс и замена."
        molecule = Chem.MolFromSmiles(variant)
        query = Chem.MolFromSmarts(smarts)
        if molecule is None or query is None:
            return f"Строка {index}: RDKit не читает заместитель или класс."
        if not molecule.HasSubstructMatch(query):
            return f"Строка {index}: класс не покрывает заместитель."
        points = _map_numbers(variant)
        for replacement in replacements:
            other = Chem.MolFromSmiles(replacement)
            if other is None or not other.HasSubstructMatch(query):
                return f"Строка {index}: замена не входит в класс."
            if _map_numbers(replacement) != points:
                return f"Строка {index}: у замены другие точки присоединения."
    return None


def _load_expansions(path: Path) -> list[dict]:
    if path is None or not Path(path).is_file():
        return []
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = payload.get("expansions") if isinstance(payload, dict) else payload
    return [row for row in rows or [] if isinstance(row, dict)]


def _validator():
    if str(CSPE_DIR) not in sys.path:
        sys.path.insert(0, str(CSPE_DIR))
    from cspe.validation.markush_validator import MarkushValidator

    return MarkushValidator()


def _covered_ids(model: dict, by_mol: dict) -> list[str]:
    covered = []
    for mol_id in model.get("source_molecules") or []:
        molecule = by_mol.get(mol_id)
        if molecule is None:
            continue
        number = _compound_number(molecule)
        if number is not None:
            covered.append(f"C{number}")
    return covered


def _copy_model(model: dict, slot: str, covered: list[str], validation: dict) -> dict:
    return {
        "id": f"M-{model.get('cluster_id')}",
        "cluster_id": model.get("cluster_id"),
        "slot": slot,
        "strategy": model.get("strategy"),
        "representation": _representation(model),
        "covered_compound_ids": covered,
        "approval": "DRAFT",
        "validation": validation,
        "visualization_smiles": model.get("visualization_smiles"),
        "visualization_file": model.get("visualization_file"),
        "allowed_combinations": model.get("allowed_combinations") or model.get("allowed_linkers") or [],
        "fragment_a": model.get("fragment_a"),
        "fragment_b": model.get("fragment_b"),
        "fragment_c": model.get("fragment_c"),
        "x_variants": model.get("x_variants") or {},
        "y_variants": model.get("y_variants") or {},
        "r_variants": model.get("r_variants") or {},
        "allowed_linkers": model.get("allowed_linkers") or [],
        "source_molecules": model.get("source_molecules") or [],
    }


def _compound_number(molecule: dict) -> int | None:
    for source in molecule.get("sources") or []:
        props = ((source.get("metadata") or {}).get("original_properties") or {})
        raw = props.get("Compound_No")
        if raw not in (None, ""):
            return int(str(raw).strip())
    return None


def _representation(model: dict) -> str:
    parts = [f"strategy={model.get('strategy')}", f"cluster={model.get('cluster_id')}"]
    for key in ("fragment_a", "fragment_b", "fragment_c"):
        if model.get(key):
            parts.append(f"{key}={model[key]}")
    combos = model.get("allowed_combinations") or model.get("allowed_linkers") or []
    parts.append("allowed=" + str(combos))
    variants = list((model.get("r_variants") or {}).values())
    if variants:
        parts.append("r=" + ",".join(variants))
    parts.append("cartesian_product_forbidden=true")
    return "; ".join(parts)
