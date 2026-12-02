"""Rule parse of the two lab notes. The model may only fill a field the rules left empty."""

from __future__ import annotations

import re
from pathlib import Path

from docx import Document


def read_docx(path: Path) -> str:
    document = Document(str(path))
    return "\n".join(p.text.strip() for p in document.paragraphs if p.text.strip())


def split_synthesis(text: str) -> dict[int, str]:
    parts = re.split(r"Соединени[ея]\s+(\d+)", text)
    found = {}
    for index in range(1, len(parts) - 1, 2):
        found[int(parts[index])] = parts[index + 1].strip()
    return found


def lcms_mass(block: str) -> float | None:
    found = re.findall(r"\[M\+H\]\D{0,3}\s*([0-9]+[,.][0-9]+)", block)
    if not found:
        return None
    return float(found[-1].replace(",", "."))


def proton_sum(block: str) -> int | None:
    nmr = block.split("ЯМР")[-1] if "ЯМР" in block else ""
    values = [int(item) for item in re.findall(r"(\d+)\s*H\s*\)", nmr)]
    return sum(values) if values else None


def maybe_fill_procedure(block: str, provider) -> str:
    """Ask the model for a procedure only when the rule text is empty. Rules win if both exist."""

    if block.strip():
        return block.strip()
    if provider is None:
        return ""
    system = (
        "Верни только текст методики из переданного фрагмента. "
        "Не добавляй реагенты, массы и номера, которых нет во фрагменте."
    )
    answer = provider.complete(system, block)
    return (answer or "").strip()
