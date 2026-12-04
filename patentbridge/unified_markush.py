"""Fit and verify one linear Markush representation from molecular graphs."""

import argparse
import json
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import combinations
from math import prod
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from rdkit import Chem, DataStructs
from rdkit.Chem import rdFMCS, rdFingerprintGenerator
from rdkit.Chem.Draw import rdMolDraw2D
from patentbridge.depict import place_cubane


def canonical(mol):
    return Chem.MolToSmiles(mol, isomericSmiles=True)


def reconstruct(parts):
    return canonical(Chem.RemoveHs(Chem.molzip(Chem.MolFromSmiles(".".join(parts)))))


def single_ring_rows(molecules):
    """Align a singly substituted ring, including the unsubstituted reference."""
    rows = {}
    for identifier, mol in molecules.items():
        rings = mol.GetRingInfo().AtomRings()
        if len(rings) != 1 or len(Chem.GetMolFrags(mol)) != 1:
            return {}
        ring = set(rings[0])
        exits = [(i, n.GetIdx(), mol.GetBondBetweenAtoms(i, n.GetIdx()))
                 for i in ring for n in mol.GetAtomWithIdx(i).GetNeighbors() if n.GetIdx() not in ring]
        if len(exits) > 1:
            return {}
        options = set()
        if exits:
            a, b, bond = exits[0]
            if bond.GetBondType() == Chem.BondType.SINGLE:
                options.add(split(mol, [(a, b, bond.GetIdx())]))
        else:
            for index in ring:
                if not mol.GetAtomWithIdx(index).GetTotalNumHs():
                    continue
                editable = Chem.RWMol(mol)
                dummy = Chem.Atom(0)
                dummy.SetAtomMapNum(1)
                editable.AddBond(index, editable.AddAtom(dummy), Chem.BondType.SINGLE)
                Chem.SanitizeMol(editable)
                options.add((canonical(editable), "[H][*:1]"))
        exact = [row for row in sorted(options) if reconstruct(row) == canonical(mol)]
        if not exact:
            return {}
        rows[identifier] = exact
    return rows


def ring_axes(mol):
    """Find paths between ring systems. Rings joined by a single bond stay separate."""
    systems = {}
    for atom in mol.GetAtoms():
        index = atom.GetIdx()
        if not atom.IsInRing() or index in systems:
            continue
        pending = [index]
        while pending:
            node = pending.pop()
            if node in systems:
                continue
            systems[node] = index
            pending.extend(b.GetOtherAtomIdx(node) for b in mol.GetAtomWithIdx(node).GetBonds() if b.IsInRing())
    representatives = sorted(set(systems.values()))
    axes = {}
    pairs = list(combinations(representatives, 2))
    for left, right in pairs + [(right, left) for left, right in pairs]:
        path = Chem.GetShortestPath(mol, left, right)
        cuts = []
        found = []
        for node in path:
            system = systems.get(node)
            if system is not None and (not found or system != found[-1]):
                found.append(system)
        if len(set(found)) != len(found):
            continue
        for a, b in zip(path, path[1:]):
            bond = mol.GetBondBetweenAtoms(a, b)
            if a in systems and systems[a] != systems.get(b) and not bond.IsInRing() and bond.GetBondType() == Chem.BondType.SINGLE:
                cuts.append((a, b, bond.GetIdx()))
        if len(cuts) == len(found) - 1:
            axes[tuple(cuts)] = len(found)
    return [cuts for cuts in axes if cuts]


def split(mol, cuts):
    labels = [(i, i) for i in range(1, len(cuts) + 1)]
    fragmented = Chem.FragmentOnBonds(mol, [edge for _, _, edge in cuts], dummyLabels=labels)
    for atom in fragmented.GetAtoms():
        if atom.GetAtomicNum() == 0:
            atom.SetAtomMapNum(atom.GetIsotope())
            atom.SetIsotope(0)
    indices = Chem.GetMolFrags(fragmented)
    pieces = Chem.GetMolFrags(fragmented, asMols=True)
    by_atom = {atom: part for nodes, part in zip(indices, pieces) for atom in nodes}
    ordered = [by_atom[a] for a, _, _ in cuts] + [by_atom[cuts[-1][1]]]
    return tuple(map(canonical, ordered))


def join_fixed_parts(parts):
    mol = Chem.MolFromSmiles(".".join(parts))
    counts = Counter(a.GetAtomMapNum() for a in mol.GetAtoms() if a.GetAtomMapNum())
    for atom in mol.GetAtoms():
        port = atom.GetAtomMapNum()
        if port and counts[port] == 1:
            atom.SetIsotope(port)
            atom.SetAtomMapNum(0)
    combined = Chem.molzip(mol)
    for atom in combined.GetAtoms():
        if atom.GetAtomicNum() == 0 and atom.GetIsotope():
            atom.SetAtomMapNum(atom.GetIsotope())
            atom.SetIsotope(0)
    return canonical(combined)


def merge_fixed_neighbors(rows):
    """Join consecutive constant pieces and retain the boundaries of varying pieces."""
    fixed = [len(set(values)) == 1 for values in zip(*rows)]
    groups = []
    for i, constant in enumerate(fixed):
        if constant and i and fixed[i - 1]:
            groups[-1].append(i)
        else:
            groups.append([i])
    return [tuple(join_fixed_parts([row[i] for i in group])
                  if len(group) > 1 else row[group[0]] for group in groups) for row in rows]


def expose_fixed_connectors(rows):
    """Split off shared acyclic prefixes next to an incoming port."""
    next_port = len(rows[0])
    expanded = [[] for _ in rows]
    for position, parts in enumerate(zip(*rows)):
        if not position or len(set(parts)) == 1:
            for row, value in zip(expanded, parts):
                row.append(value)
            continue
        splits = {}
        for value in set(parts):
            mol = Chem.MolFromSmiles(value)
            entry = next(a for a in mol.GetAtoms() if a.GetAtomMapNum() == position)
            connector = entry.GetNeighbors()[0]
            if connector.IsInRing() or connector.GetDegree() != 2:
                break
            other = next(a for a in connector.GetNeighbors() if a.GetIdx() != entry.GetIdx())
            bond = mol.GetBondBetweenAtoms(connector.GetIdx(), other.GetIdx())
            if bond.GetBondType() != Chem.BondType.SINGLE:
                break
            cut = Chem.FragmentOnBonds(mol, [bond.GetIdx()], dummyLabels=[(next_port, next_port)])
            for atom in cut.GetAtoms():
                if atom.GetAtomicNum() == 0 and not atom.GetAtomMapNum():
                    atom.SetAtomMapNum(atom.GetIsotope())
                    atom.SetIsotope(0)
            fragments = sorted(Chem.GetMolFrags(cut, asMols=True),
                               key=lambda part: not any(a.GetAtomMapNum() == position for a in part.GetAtoms()))
            splits[value] = tuple(map(canonical, fragments))
        if len(splits) == len(set(parts)) and len({pair[0] for pair in splits.values()}) == 1:
            for row, value in zip(expanded, parts):
                row.extend(splits[value])
            next_port += 1
        else:
            for row, value in zip(expanded, parts):
                row.append(value)
    return expanded


@lru_cache(maxsize=256)
def common_highlights(values):
    """Highlight conservative atoms only where mapping is unique across every variant."""
    tagged = [Chem.MolFromSmiles(value) for value in values]
    if len(tagged) == 1:
        return {values[0]: [a.GetIdx() for a in tagged[0].GetAtoms() if a.GetAtomicNum()]}
    signatures = [[(a.GetAtomicNum(), a.GetIsotope(), a.GetFormalCharge(), a.GetIsAromatic())
                   for a in mol.GetAtoms()] for mol in tagged]
    for mol in tagged:
        for atom in mol.GetAtoms():
            ports = sum(1 << n.GetAtomMapNum() for n in atom.GetNeighbors() if n.GetAtomMapNum())
            if atom.GetAtomMapNum():
                tag = 100000 + atom.GetAtomMapNum()
            elif ports:
                # Align the attachment positions even if their elements differ.
                # They are highlighted only if their full signatures agree.
                tag = 200000 + ports
            else:
                tag = atom.GetIsotope() * 128 + atom.GetAtomicNum()
            atom.SetIsotope(tag)
    params = rdFMCS.MCSParameters()
    params.Timeout = 3
    params.AtomTyper = rdFMCS.AtomCompare.CompareIsotopes
    params.AtomCompareParameters.RingMatchesRingOnly = True
    params.BondTyper = rdFMCS.BondCompare.CompareOrderExact
    required = {a.GetIsotope() for a in tagged[0].GetAtoms() if a.GetAtomMapNum()}

    class Anchored(rdFMCS.MCSAcceptance):
        def __call__(self, mol1, mol2, atom_pairs, bond_pairs, parameters):
            return required <= {mol1.GetAtomWithIdx(i).GetIsotope() for i, _ in atom_pairs}

    params.ShouldAcceptMCS = Anchored()
    mcs = rdFMCS.FindMCS(tagged, params)
    query = mcs.queryMol
    if mcs.canceled or not query or not mcs.numAtoms:
        return {value: [] for value in values}
    mappings = [mol.GetSubstructMatches(query, uniquify=False) for mol in tagged]
    if not all(mappings):
        return {value: [] for value in values}
    invariant = {q for q in range(query.GetNumAtoms())
                 if len({signature[match[q]] for signature, matches in zip(signatures, mappings)
                         for match in matches}) == 1 and signatures[0][mappings[0][0][q]][0]}
    return {value: sorted(set.intersection(*({match[q] for q in invariant} for match in matches)))
            for value, matches in zip(values, mappings)}


def draw_structure(value, highlights, width, height, schematic=False):
    import io
    mol = Chem.MolFromSmiles(value)
    place_cubane(mol)
    drawer = rdMolDraw2D.MolDraw2DCairo(width, height)
    opts = drawer.drawOptions()
    if schematic:
        opts.useBWAtomPalette()
    for atom in mol.GetAtoms():
        if atom.GetAtomMapNum():
            opts.atomLabels[atom.GetIdx()] = f"*{atom.GetAtomMapNum()}"
        elif schematic and atom.GetAtomicNum() == 0 and atom.GetIsotope() >= 100:
            opts.atomLabels[atom.GetIdx()] = f"P{atom.GetIsotope() - 100}"
        elif schematic and atom.GetIsotope() >= 1000:
            slot, letter = divmod(atom.GetIsotope() - 1000, 32)
            opts.atomLabels[atom.GetIdx()] = f"P{slot}{chr(97 + letter)}"
            atom.SetIsotope(0)
    drawer.DrawMolecule(mol, highlightAtoms=highlights,
                        highlightAtomColors={i: (0.32, 0.79, 0.60) for i in highlights})
    drawer.FinishDrawing()
    return Image.open(io.BytesIO(drawer.GetDrawingText())).convert("RGB")


def render(output, name, sequence, allowed, coverage):
    font = ImageFont.truetype("arial.ttf", 23)
    title = ImageFont.truetype("arial.ttf", 32)
    for page, first in enumerate(range(0, len(sequence), 3), 1):
        slots = sequence[first:first + 3]
        ncols = 4
        height = 130 + sum(44 + 220 * ((len(slot["variants"]) + ncols - 1) // ncols) for slot in slots)
        image = Image.new("RGB", (1320, height), "white")
        ctx = ImageDraw.Draw(image)
        ctx.text((24, 22), f"{name}  |  {coverage} verified graphs  |  Sheet {page}", "#102a43", font=title)
        ctx.text((24, 70), "Green: conserved atoms. Matching numbered ports join. Only listed tuples are allowed.", "#364f64", font=font)
        y = 130
        for slot in slots:
            ctx.text((24, y), f"Position {slot['position']}  |  {len(slot['variants'])} variant(s)", "#102a43", font=font)
            y += 44
            for i, (identifier, item) in enumerate(slot["variants"].items()):
                x = 25 + (i % ncols) * 325
                top = y + (i // ncols) * 220
                image.paste(draw_structure(item["smiles"], item["conserved_atoms"], 300, 180), (x, top))
                ctx.text((x + 10, top + 184), identifier, "#102a43", font=font)
            y += 220 * ((len(slot["variants"]) + ncols - 1) // ncols)
        image.save(output / f"{name}_positions_{page}.png")
    height = 125 + 29 * len(allowed)
    image = Image.new("RGB", (1320, height), "white")
    ctx = ImageDraw.Draw(image)
    ctx.text((25, 20), f"{name}  |  Allowed combinations", "#102a43", font=title)
    ctx.text((25, 72), "Source molecule           Position variants (join matching numbered ports)", "#364f64", font=font)
    for i, (key, values) in enumerate(allowed.items()):
        ctx.text((25, 114 + i * 29), f"{key}                        {'  /  '.join(values)}", "#102a43", font=font)
    image.save(output / f"{name}_combinations.png")


def terminal_consensus(slot):
    """Depict the shared aromatic ring and branches of simple terminal variants."""
    examples = []
    for item in slot["variants"].values():
        mol = Chem.MolFromSmiles(item["smiles"])
        rings = mol.GetRingInfo().AtomRings()
        ports = [atom for atom in mol.GetAtoms() if atom.GetAtomMapNum()]
        if (len(rings) != 1 or len(ports) != 1
                or ports[0].GetNeighbors()[0].GetIdx() not in rings[0]
                or not all(mol.GetAtomWithIdx(i).GetIsAromatic() for i in rings[0])):
            return None
        examples.append((mol, set(rings[0]), ports[0].GetIdx(), set(item["conserved_atoms"])))
    mol, ring, port, common = examples[0]
    if len({len(r) for _, r, _, _ in examples}) != 1 or len(ring & common) < 2:
        return None
    keep = ring | {port} | common
    editable = Chem.RWMol(mol)
    for letter, index in enumerate(sorted(ring - common)):
        atom = editable.GetAtomWithIdx(index)
        atom.SetIsotope(1000 + 32 * slot["position"] + letter)
        if atom.GetAtomicNum() == 7 and any(n.GetIdx() not in keep for n in atom.GetNeighbors()):
            atom.SetNumExplicitHs(1)
    for index in reversed(range(mol.GetNumAtoms())):
        if index not in keep:
            editable.RemoveAtom(index)
    try:
        Chem.SanitizeMol(editable)
    except (ValueError, RuntimeError):
        return None
    if len(Chem.GetMolFrags(editable)) != 1:
        return None
    return canonical(editable)


def draw_unified_scaffold(positions):
    """Draw the common scheme with the same position labels in every export."""
    scaffold = []
    for slot in positions:
        sample = next(iter(slot["variants"].values()))["smiles"]
        if len(slot["variants"]) == 1:
            scaffold.append(sample)
        else:
            ports = [a.GetAtomMapNum() for a in Chem.MolFromSmiles(sample).GetAtoms() if a.GetAtomMapNum()]
            variable = f"[{100 + slot['position']}*]"
            consensus = terminal_consensus(slot) if len(ports) == 1 else None
            scaffold.append(consensus or variable + "".join(f"([*:{port}])" for port in ports))
    combined = canonical(Chem.molzip(Chem.MolFromSmiles(".".join(scaffold))))
    return draw_structure(combined, [], 780, 225, schematic=True)


def render_narrow_sheet(path, label, family, width_label="Узкая"):
    """Render a self-contained Markush definition on one sheet."""
    sequence = family["positions"]
    allowed = family["allowed"]
    columns = 6
    card_width, card_height = 230, 171
    body_height = sum(42 + card_height * ((len(slot["variants"]) + columns - 1) // columns)
                      for slot in sequence)
    rows_per_column = (len(allowed) + 1) // 2
    width = 1420
    image = Image.new("RGB", (width, 428 + body_height + 28 * rows_per_column), "white")
    ctx = ImageDraw.Draw(image)
    title = ImageFont.truetype("arial.ttf", 33)
    regular = ImageFont.truetype("arial.ttf", 24)
    small = ImageFont.truetype("arial.ttf", 20)
    ink, muted = "#102a43", "#364f64"
    heading = f"{width_label} формула Маркуша" if family["status"] == "EXACT_SHARED_TEMPLATE" else "Исходные структуры"
    ctx.text((24, 20), f"{heading} · {label} · {len(allowed)} структур", ink, font=title)
    if family["status"] == "EXACT_SHARED_TEMPLATE":
        image.paste(draw_unified_scaffold(sequence), (24, 61))
    else:
        ctx.text((24, 110), "Подтверждённое разбиение с общими структурными позициями не найдено.", muted, font=small)
    ctx.text((24, 292), "Буквы у позиций кольца уточняются совместно по рисункам вариантов ниже.", muted, font=small)
    ctx.text((24, 318), "Соединяются атомы у одинаковых меток *. Зелёным показаны найденные общие атомы.", muted, font=small)
    top = 351
    for slot in sequence:
        variants = slot["variants"]
        descriptor = "постоянный фрагмент" if len(variants) == 1 else f"вариантов: {len(variants)}"
        ctx.rectangle((16, top, width - 16, top + 36), fill="#edf4f8")
        ctx.text((24, top + 4), f"P{slot['position']} · {descriptor}", ink, font=regular)
        top += 42
        for i, (identifier, item) in enumerate(variants.items()):
            x = 20 + i % columns * card_width
            y = top + i // columns * card_height
            image.paste(draw_structure(item["smiles"], item["conserved_atoms"], card_width - 12, 139), (x, y))
            ctx.text((x + 12, y + 139), identifier, ink, font=small)
        top += card_height * ((len(variants) + columns - 1) // columns)
    ctx.rectangle((16, top, width - 16, top + 36), fill="#edf4f8")
    row_title = "Допустимые сочетания. M/B — гипотезы без экспериментальных данных." if width_label != "Узкая" else "Допустимы только перечисленные сочетания"
    ctx.text((24, top + 4), row_title, ink, font=regular)
    for i, (compound, variants) in enumerate(allowed.items()):
        x = 24 + i // rows_per_column * (width // 2)
        y = top + 45 + i % rows_per_column * 28
        ctx.text((x, y), f"{compound}     " + "  /  ".join(variants), ink, font=small)
    image.save(path)


def fit(records, output, label):
    if not records:
        raise ValueError("No structures supplied")
    candidates = defaultdict(dict)
    by_id = {}
    molecules = {}
    for record in sorted(records, key=lambda item: item["molecule_id"]):
        identifier = record["molecule_id"]
        smiles = record["canonical_smiles"]
        mol = Chem.MolFromSmiles(smiles)
        if mol is None or identifier in by_id:
            raise ValueError(f"Invalid structure or duplicate identifier: {identifier}")
        by_id[identifier] = canonical(mol)
        molecules[identifier] = mol
        options = defaultdict(set)
        for cuts in ring_axes(mol):
            parts = split(mol, cuts)
            if reconstruct(parts) == by_id[identifier]:
                options[len(parts)].add(parts)
        for length, values in options.items():
            candidates[length][identifier] = sorted(values)

    fingerprint_generator = rdFingerprintGenerator.GetMorganGenerator(radius=2)

    @lru_cache(maxsize=None)
    def fingerprint(smiles):
        return fingerprint_generator.GetFingerprint(Chem.MolFromSmiles(smiles))

    def select(cohort):
        length = len(next(iter(cohort.values()))[0])
        support = Counter((i, part) for options in cohort.values()
                          for i, part in {(i, part) for row in options for i, part in enumerate(row)})
        def exact_support(row):
            return sum(support[i, part] ** 2 for i, part in enumerate(row))

        yield tuple(max(options, key=lambda row: (exact_support(row), support[0, row[0]], row))
                    for options in cohort.values())
        if length == 1:
            return
        for i in (0, length - 1):
            seeds = Counter({part: count for (position, part), count in support.items() if position == i})
            for seed, _ in sorted(seeds.items(), key=lambda item: (-item[1], item[0]))[:5]:
                seed_fp = fingerprint(seed)
                yield tuple(max(options, key=lambda row: (
                    DataStructs.TanimotoSimilarity(fingerprint(row[i]), seed_fp), exact_support(row), row))
                    for options in cohort.values())

    report = {"input": len(records), "families": []}
    complete = {length: cohort for length, cohort in candidates.items() if len(cohort) == len(records)}
    if not complete:
        ring_rows = single_ring_rows(molecules)
        if ring_rows and set.intersection(*({row[0] for row in rows} for rows in ring_rows.values())):
            complete[2] = ring_rows
    if not complete:
        # Acyclic or mixed sets can still share a two-position template.
        bond_candidates = {}
        for identifier, mol in molecules.items():
            options = set()
            for bond in mol.GetBonds():
                if bond.IsInRing() or bond.GetBondType() != Chem.BondType.SINGLE:
                    continue
                a, b = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
                for left, right in ((a, b), (b, a)):
                    parts = split(mol, [(left, right, bond.GetIdx())])
                    if reconstruct(parts) == by_id[identifier]:
                        options.add(parts)
            if options:
                bond_candidates[identifier] = sorted(options)
        if len(bond_candidates) == len(records):
            complete[2] = bond_candidates
    for length in sorted([*complete, 1], reverse=True):
        cohort = complete.get(length, {identifier: [(smiles,)] for identifier, smiles in by_id.items()})
        def rank(rows):
            common_atoms = []
            variants = []
            for column in zip(*rows):
                values = tuple(sorted(set(column)))
                common_atoms.append(min(map(len, common_highlights(values).values())))
                variants.append(len(values))
            return (sum(common_atoms), min(common_atoms[0], common_atoms[-1]), -sum(variants))

        choices = [merge_fixed_neighbors(expose_fixed_connectors(rows)) for rows in dict.fromkeys(select(cohort))]
        selected = max(choices, key=rank)
        sequence = []
        lookup = []
        for i, parts in enumerate(zip(*selected), 1):
            variants = sorted(set(parts))
            highlighted = common_highlights(tuple(variants))
            position = {"position": i, "variants": {}}
            identifiers = {}
            for ordinal, smiles in enumerate(variants, 1):
                key = f"P{i}.{ordinal}"
                identifiers[smiles] = key
                position["variants"][key] = {"smiles": smiles, "conserved_atoms": highlighted[smiles]}
            sequence.append(position)
            lookup.append(identifiers)
        # A list of whole molecules or an alignment with no common atom
        # provides no chemically informative shared representation.
        has_shared_atoms = any(all(item["conserved_atoms"] for item in slot["variants"].values())
                               for slot in sequence)
        if length > 1 and not has_shared_atoms:
            continue
        allowed = {identifier: [mapping[part] for mapping, part in zip(lookup, row)]
                   for identifier, row in zip(cohort, selected)}
        for identifier, keys in allowed.items():
            smiles = [slot["variants"][key]["smiles"] for slot, key in zip(sequence, keys)]
            if reconstruct(smiles) != by_id[identifier]:
                raise ValueError(f"{identifier} failed exact graph reconstruction")
        name = f"{label}_unified"
        render(output, name, sequence, allowed, len(cohort))
        family = {"name": name, "coverage": len(cohort),
            "status": "EXACT_SHARED_TEMPLATE" if length > 1 else "NO_SHARED_TEMPLATE_FOUND",
            "search_positions": length,
            "cartesian_upper_bound": prod(len(slot["variants"]) for slot in sequence),
            "positions": sequence, "allowed": allowed}
        caption = {"old15": "исходный набор", "new32": "Химрар2"}.get(label, label)
        render_narrow_sheet(output / f"{name}_narrow.png", caption, family)
        report["families"].append(family)
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("molecules", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("label")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    result = fit(json.loads(args.molecules.read_text(encoding="utf-8")), args.output, args.label)
    (args.output / f"{args.label}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print([(item["name"], item["coverage"], item["cartesian_upper_bound"])
           for item in result["families"]])
