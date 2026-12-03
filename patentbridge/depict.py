"""Draw a cubane cage as a cube. Ordinary 2D layout flattens it into a ladder."""

from __future__ import annotations

from math import atan2, cos, sin

from rdkit import Chem
from rdkit.Chem import AllChem
from rdkit.Chem import rdDepictor
from rdkit.Geometry import Point3D

_CUBANE = Chem.MolFromSmiles("C12C3C4C1C5C4C3C25")
_TEMPLATE: list[tuple[float, float]] | None = None


def redraw_formula(model: dict, png_path) -> None:
    """Replace the engine picture when it contains cubane. Other formulas stay as drawn."""

    from pathlib import Path

    from rdkit.Chem import Draw

    molecule = _formula_molecule(model)
    if molecule is None or not place_cubane(molecule):
        return
    drawer = Draw.rdMolDraw2D.MolDraw2DCairo(1200, 700)
    options = drawer.drawOptions()
    for atom in molecule.GetAtoms():
        if atom.GetAtomicNum() == 0 and atom.GetIsotope() in (100, 200):
            options.atomLabels[atom.GetIdx()] = "X" if atom.GetIsotope() == 100 else "Y"
    drawer.DrawMolecule(molecule)
    drawer.FinishDrawing()
    Path(png_path).write_bytes(drawer.GetDrawingText())


def _formula_molecule(model: dict):
    from rdkit import Chem
    from rdkit.Chem import rdDepictor

    strategy = model.get("strategy")
    fragment_a = model.get("fragment_a")
    fragment_b = model.get("fragment_b")
    if not fragment_a or not fragment_b or strategy not in {"VARIABLE_LINKER", "MULTI_REGION", "RECURSIVE_MULTI_REGION"}:
        return None
    parts = [fragment_a, "[*:1]-[100*]-[*:2]", fragment_b]
    if strategy == "MULTI_REGION":
        parts.append("[*:3]-[200*]")
    elif strategy == "RECURSIVE_MULTI_REGION" and model.get("fragment_c"):
        parts.extend(["[*:3]-[200*]-[*:4]", model["fragment_c"]])
    try:
        molecule = Chem.molzip(Chem.MolFromSmiles(".".join(parts)))
        Chem.SanitizeMol(molecule)
    except Exception:
        return None
    rdDepictor.Compute2DCoords(molecule)
    return molecule


def place_cubane(molecule: Chem.Mol) -> bool:
    """Keep the ordinary layout and replace only the eight cage atoms with a cube."""

    if molecule.GetNumConformers() == 0:
        rdDepictor.Compute2DCoords(molecule)
    match = molecule.GetSubstructMatch(_CUBANE)
    if len(match) != 8:
        return False
    template = _cube_points()
    conf = molecule.GetConformer()
    current = [(conf.GetAtomPosition(index).x, conf.GetAtomPosition(index).y) for index in match]
    cx = sum(point[0] for point in current) / 8
    cy = sum(point[1] for point in current) / 8
    radius = sum(((point[0] - cx) ** 2 + (point[1] - cy) ** 2) ** 0.5 for point in current) / 8 or 1.0
    tx = sum(point[0] for point in template) / 8
    ty = sum(point[1] for point in template) / 8
    tradius = sum(((point[0] - tx) ** 2 + (point[1] - ty) ** 2) ** 0.5 for point in template) / 8 or 1.0
    scale = radius / tradius
    outside = []
    cage = set(match)
    for index in match:
        for neighbor in molecule.GetAtomWithIdx(index).GetNeighbors():
            if neighbor.GetIdx() not in cage:
                position = conf.GetAtomPosition(neighbor.GetIdx())
                outside.append((index, position.x, position.y))
    cos_a, sin_a = _alignment(match, template, outside, cx, cy, tx, ty, scale)
    for index, point in zip(match, template):
        dx = (point[0] - tx) * scale
        dy = (point[1] - ty) * scale
        conf.SetAtomPosition(index, Point3D(cx + dx * cos_a - dy * sin_a, cy + dx * sin_a + dy * cos_a, 0.0))
    return True


def _cube_points() -> list[tuple[float, float]]:
    global _TEMPLATE
    if _TEMPLATE is not None:
        return _TEMPLATE
    molecule = Chem.AddHs(Chem.Mol(_CUBANE))
    AllChem.EmbedMolecule(molecule, randomSeed=1)
    AllChem.MMFFOptimizeMolecule(molecule)
    conformer = molecule.GetConformer()
    points = []
    for index in range(8):
        point = conformer.GetAtomPosition(index)
        points.append((point.x - 0.55 * point.z, point.y + 0.35 * point.z))
    _TEMPLATE = points
    return points


def _alignment(match, template, outside, cx, cy, tx, ty, scale) -> tuple[float, float]:
    if not outside:
        return 1.0, 0.0
    index, ox, oy = outside[0]
    position = match.index(index)
    dx = (template[position][0] - tx) * scale
    dy = (template[position][1] - ty) * scale
    target_x, target_y = ox - cx, oy - cy
    turn = atan2(dx * target_y - dy * target_x, dx * target_x + dy * target_y)
    return cos(turn), sin(turn)
