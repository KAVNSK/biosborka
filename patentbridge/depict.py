"""Draw a cubane cage as a cube. Ordinary 2D layout flattens it into a ladder."""

from __future__ import annotations

from math import atan2, cos, sin

from rdkit import Chem
from rdkit.Chem import rdDepictor
from rdkit.Geometry import Point3D

_CUBANE = Chem.MolFromSmiles("C12C3C4C1C5C4C3C25")


def place_cubane(molecule: Chem.Mol) -> bool:
    """Prepare a 2D layout, then draw each cubane cage in perspective."""

    if molecule.GetNumConformers() == 0 or molecule.GetConformer().Is3D():
        rdDepictor.Compute2DCoords(molecule)
    matches = molecule.GetSubstructMatches(_CUBANE)
    for match in matches:
        _place_cage(molecule, match)
    return bool(matches)


def _place_cage(molecule: Chem.Mol, match: tuple[int, ...]) -> None:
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


def _cube_points() -> list[tuple[float, float]]:
    # Atom order of _CUBANE: 0-1-2-3 is one four-membered face,
    # 7-6-5-4 the other; cross-face bonds are 0-7, 1-6, 2-5, 3-4.
    # An explicit graph-preserving perspective avoids a flattened ladder:
    # a force-field conformer can project edge-on even when its 3D geometry is sound.
    return [
        (0.0, 0.0), (1.6, 0.0), (1.6, 1.6), (0.0, 1.6),
        (0.55, 1.05), (2.15, 1.05), (2.15, -0.55), (0.55, -0.55),
    ]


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
