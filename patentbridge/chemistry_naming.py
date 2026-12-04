"""Conservative, human-readable descriptions of Markush fragments.

This module deliberately does not pretend that RDKit generates IUPAC names.
Common substituents are named from an explicit dictionary; all other fragments
are described from their ring atoms, heteroatoms, isotopes and attachment points.
"""

from __future__ import annotations

from collections import Counter
from functools import lru_cache

from rdkit import Chem
from rdkit.Chem import rdMolDescriptors


_COMMON = {
    "CC(C)c1ncccc1[*:3]": ("2-изопропилпиридин-3-ил", "2-isopropylpyridin-3-yl"),
    "CC(C)c1ncncc1[*:3]": ("4-изопропилпиримидин-5-ил", "4-isopropylpyrimidin-5-yl"),
    "FC(F)Oc1ncccc1[*:3]": ("2-(дифторметокси)пиридин-3-ил", "2-(difluoromethoxy)pyridin-3-yl"),
    "c1cnc(C2CC2)c([*:3])c1": ("2-циклопропилпиридин-3-ил", "2-cyclopropylpyridin-3-yl"),
    "n1c([*:1])nc c c1[*:2]".replace(" ", ""): ("пиримидин-2,4-диил", "pyrimidine-2,4-diyl"),
    "n1c([*:1])nc c([*:2])c1".replace(" ", ""): ("пиримидин-2,5-диил", "pyrimidine-2,5-diyl"),
    "n1nc([*:1])ccc1[*:2]": ("пиридазин-3,6-диил", "pyridazine-3,6-diyl"),
    "n1c([*:1])cnc([*:2])c1": ("пиразин-2,5-диил", "pyrazine-2,5-diyl"),
    "n1c([*:1])c([*:2])ncc1": ("пиразин-2,3-диил", "pyrazine-2,3-diyl"),
    "c1c(F)c([*:1])ccc1[*:2]": ("2-фторбензол-1,4-диил", "2-fluorobenzene-1,4-diyl"),

    "FC(F)[*:1]": ("дифторметил", "difluoromethyl"),
    "c1cc([*:1])ccc1[*:2]": ("бензол-1,4-диил", "benzene-1,4-diyl"),
    "c1c([*:1])cccc1[*:2]": ("бензол-1,3-диил", "benzene-1,3-diyl"),
    "c1ccc([*:1])c([*:2])c1": ("бензол-1,2-диил", "benzene-1,2-diyl"),
    "n1c([*:1])ccc([*:2])c1": ("пиридин-2,5-диил", "pyridine-2,5-diyl"),
    "n1c([*:1])cc([*:2])cc1": ("пиридин-2,4-диил", "pyridine-2,4-diyl"),
    "n1cc([*:1])cc([*:2])c1": ("пиридин-3,5-диил", "pyridine-3,5-diyl"),
    "n1c([*:1])cccc1[*:2]": ("пиридин-2,6-диил", "pyridine-2,6-diyl"),
    "n1cc([*:1])c([*:2])cc1": ("пиридин-3,4-диил", "pyridine-3,4-diyl"),
    "n1c([*:1])c([*:2])ccc1": ("пиридин-2,3-диил", "pyridine-2,3-diyl"),
    "C[*:1]": ("метил", "methyl"),
    "CC[*:1]": ("этил", "ethyl"),
    "CCC[*:1]": ("пропил", "propyl"),
    "CC(C)(C)[*:1]": ("трет-бутил", "tert-butyl"),
    "O[*:1]": ("гидрокси", "hydroxy"),
    "N[*:1]": ("амино", "amino"),
    "N#C[*:1]": ("циано", "cyano"),
    "FC(F)(F)[*:1]": ("трифторметил", "trifluoromethyl"),
    "FC(F)(F)O[*:1]": ("трифторметокси", "trifluoromethoxy"),
    "CCO[*:1]": ("этокси", "ethoxy"),
    "C1CCC1[*:1]": ("циклобутил", "cyclobutyl"),
    "C1CCCC1[*:1]": ("циклопентил", "cyclopentyl"),
    "C1CCCCC1[*:1]": ("циклогексил", "cyclohexyl"),
    "n1ccccc1[*:1]": ("пиридин-2-ил", "pyridin-2-yl"),
    "n1cccc([*:1])c1": ("пиридин-3-ил", "pyridin-3-yl"),
    "n1ccc([*:1])cc1": ("пиридин-4-ил", "pyridin-4-yl"),
    "O([*:1])[*:2]": ("кислородный мостик", "oxygen linker"),
    "C1C2C3C1C4C2C3C4[*:1]": ("кубанильный фрагмент", "cubanyl fragment"),
    "CO[*:1]": ("метокси", "methoxy"),
    "F[*:1]": ("фтор", "fluoro"),
    "Cl[*:1]": ("хлор", "chloro"),
    "Br[*:1]": ("бром", "bromo"),
    "I[*:1]": ("иод", "iodo"),
    "CC(C)[*:1]": ("изопропил", "isopropyl"),
    "C1CC1[*:1]": ("циклопропил", "cyclopropyl"),
    "c1ccccc1[*:1]": ("фенил", "phenyl"),
    "[H][*:1]": ("водород", "hydrogen"),
    "C([*:1])[*:2]": ("метиленовый мостик", "methylene linker"),
    "[2H]C([2H])([2H])[*:3]": ("тридейтерометил", "trideuteriomethyl"),
}

_ELEMENT_RU = {"N": "N", "O": "O", "S": "S", "P": "P", "F": "F", "Cl": "Cl", "Br": "Br", "I": "I"}
_ELEMENT_EN = {"N": "nitrogen", "O": "oxygen", "S": "sulfur", "P": "phosphorus", "F": "fluorine", "Cl": "chlorine", "Br": "bromine", "I": "iodine"}
_ISOTOPE_RU = {2: "дейтерия", 3: "трития"}
_ISOTOPE_EN = {2: "deuterium", 3: "tritium"}


def _canonical(smiles: str) -> str:
    mol = Chem.MolFromSmiles(str(smiles or ""))
    if mol is None:
        return ""
    return Chem.MolToSmiles(mol, canonical=True, isomericSmiles=True)


def _name_key(mol) -> str:
    """Canonical fragment key with attachment-map numbers ignored for naming."""
    copy = Chem.Mol(mol)
    for atom in copy.GetAtoms():
        if atom.GetAtomicNum() == 0:
            atom.SetAtomMapNum(0)
    return Chem.MolToSmiles(copy, canonical=True, isomericSmiles=True)


@lru_cache(maxsize=1)
def _canonical_names() -> dict[str, tuple[str, str]]:
    rows = {}
    for smiles, name in _COMMON.items():
        molecule = Chem.MolFromSmiles(smiles)
        if molecule is not None:
            rows[_name_key(molecule)] = name
    return rows


def _ring_class(mol) -> tuple[str, list[str], int]:
    """Classify the ring system using heteroatoms that are actually in rings.

    Exocyclic F/O/N substituents do not turn a phenyl ring into a heteroaryl.
    """
    ring_atoms = [tuple(ring) for ring in mol.GetRingInfo().AtomRings()]
    aromatic_rings = []
    hetero_ring_elements = Counter()
    has_hetero_ring = False
    for ring in ring_atoms:
        atoms = [mol.GetAtomWithIdx(index) for index in ring]
        if any(atom.GetAtomicNum() not in (0, 6) for atom in atoms):
            has_hetero_ring = True
        if atoms and all(atom.GetIsAromatic() for atom in atoms):
            aromatic_rings.append(ring)
            for atom in atoms:
                if atom.GetAtomicNum() not in (0, 6):
                    hetero_ring_elements[atom.GetSymbol()] += 1
    # Include nonaromatic ring heteroatoms in descriptive metadata as well.
    all_ring_hetero = {mol.GetAtomWithIdx(i).GetSymbol() for ring in ring_atoms for i in ring
                       if mol.GetAtomWithIdx(i).GetAtomicNum() not in (0, 6)}
    if aromatic_rings and hetero_ring_elements:
        kind = "fused_heteroaromatic" if any(len(set(a) & set(b)) >= 2 for a in aromatic_rings for b in ring_atoms if a != b) else "heteroaromatic"
    elif aromatic_rings:
        kind = "aromatic_carbocyclic"
    elif has_hetero_ring:
        kind = "heterocyclic"
    elif ring_atoms:
        kind = "carbocyclic"
    else:
        kind = "acyclic"
    return kind, sorted(all_ring_hetero), len(ring_atoms)


def _isotope_counts(mol) -> Counter:
    counts = Counter()
    for atom in mol.GetAtoms():
        isotope = atom.GetIsotope()
        if isotope:
            counts[(atom.GetSymbol(), isotope)] += 1
    return counts


def _generic_name(mol, variable_id: str, language: str) -> str:
    kind, ring_hetero, ring_count = _ring_class(mol)
    isotopes = _isotope_counts(mol)
    has_dummy = any(atom.GetAtomicNum() == 0 for atom in mol.GetAtoms())
    attachment_count = sum(1 for atom in mol.GetAtoms() if atom.GetAtomicNum() == 0)

    if language == "en":
        names = {
            "fused_heteroaromatic": "fused heterocyclic fragment containing an aromatic heterocycle",
            "heteroaromatic": "heteroaromatic fragment",
            "aromatic_carbocyclic": "aromatic carbocyclic fragment",
            "heterocyclic": "heterocyclic fragment",
            "carbocyclic": "carbocyclic fragment",
            "acyclic": "aliphatic fragment",
        }
        name = names[kind]
        if ring_hetero:
            elements = ", ".join(_ELEMENT_EN.get(element, element) for element in ring_hetero)
            name += f" (ring heteroatoms: {elements})"
        if isotopes:
            labels = []
            for (symbol, isotope), count in sorted(isotopes.items()):
                isotope_name = _ISOTOPE_EN.get(isotope, f"isotope {isotope} of {symbol}")
                labels.append(f"{count} {isotope_name} atom(s)")
            name += " (" + ", ".join(labels) + ")"
        if has_dummy:
            name += f"; {attachment_count} attachment point(s)"
        return name.strip()

    names = {
        "fused_heteroaromatic": "конденсированный гетероциклический фрагмент с ароматическим гетероциклом",
        "heteroaromatic": "гетероароматический фрагмент",
        "aromatic_carbocyclic": "ароматический карбоциклический фрагмент",
        "heterocyclic": "гетероциклический фрагмент",
        "carbocyclic": "карбоциклический фрагмент",
        "acyclic": "алифатический фрагмент",
    }
    name = names[kind]
    if ring_hetero:
        elements = ", ".join(_ELEMENT_RU.get(element, element) for element in ring_hetero)
        name += f" (гетероатомы кольца: {elements})"
    if isotopes:
        labels = []
        for (symbol, isotope), count in sorted(isotopes.items()):
            isotope_name = _ISOTOPE_RU.get(isotope, f"изотоп {isotope} элемента {symbol}")
            count_word = "атом" if count == 1 else "атома" if 2 <= count <= 4 else "атомов"
            labels.append(f"{count} {count_word} {isotope_name}")
        name += " (" + ", ".join(labels) + ")"
    if has_dummy:
        name += f"; точек присоединения: {attachment_count}"
    return name.strip()


def describe_fragment(smiles: str, variable_id: str = "", language: str = "ru") -> dict:
    """Return a cautious label, isotope-aware formula and attachment metadata."""
    raw = str(smiles or "")
    mol = Chem.MolFromSmiles(raw)
    if mol is None:
        label = f"структурный фрагмент {variable_id}" if language != "en" else f"structural fragment {variable_id}"
        return {
            "variable_id": variable_id, "name": label, "formula": None,
            "canonical_smiles": None, "attachment_points": [],
            "is_systematic_name": False, "parse_status": "INVALID_SMILES",
            "ring_class": None, "isotopes": [],
        }

    canonical = Chem.MolToSmiles(mol, canonical=True, isomericSmiles=True)
    known = _canonical_names().get(_name_key(mol))
    attachment_points = sorted({a.GetAtomMapNum() for a in mol.GetAtoms() if a.GetAtomicNum() == 0 and a.GetAtomMapNum()})
    isotope_counts = _isotope_counts(mol)
    ring_class, ring_hetero, ring_count = _ring_class(mol)
    if known:
        name = known[1] if language == "en" else known[0]
        if variable_id:
            name = name
    else:
        name = _generic_name(mol, variable_id, language)

    try:
        formula = rdMolDescriptors.CalcMolFormula(mol, separateIsotopes=True)
    except TypeError:
        formula = rdMolDescriptors.CalcMolFormula(mol)
    except Exception:
        formula = None

    isotopes = [
        {"element": symbol, "mass_number": isotope, "count": count}
        for (symbol, isotope), count in sorted(isotope_counts.items())
    ]
    return {
        "variable_id": variable_id,
        "name": name,
        "formula": formula,
        "canonical_smiles": canonical,
        "attachment_points": attachment_points,
        "is_systematic_name": False,
        "name_source": "EXACT_FRAGMENT_DICTIONARY" if known else "GRAPH_DESCRIPTION",
        "parse_status": "OK",
        "ring_class": ring_class,
        "ring_count": ring_count,
        "ring_heteroatoms": ring_hetero,
        "isotopes": isotopes,
    }


def variable_definitions(model: dict, language: str = "ru") -> list[dict]:
    """Flatten variable registries without creating new combinations."""
    rows: list[dict] = []
    for key, label in (("x_variants", "X"), ("y_variants", "Y"), ("r_variants", "R")):
        for variant_id, smiles in (model.get(key) or {}).items():
            rows.append(describe_fragment(str(smiles), f"{label} ({variant_id})", language))
    for item in model.get("allowed_linkers") or []:
        variant_id = str(item.get("variant_id") or "L")
        rows.append(describe_fragment(str(item.get("linker_smiles") or ""), f"L ({variant_id})", language))
    return rows
