"""Rule parse of the two lab notes. The model may only fill a field the rules left empty."""

from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph


def read_docx(path: Path) -> str:
    """Read paragraphs and tables in the order they appear on the page."""

    document = Document(str(path))
    lines = []
    for child in document.element.body:
        if child.tag == qn("w:p"):
            text = Paragraph(child, document).text.strip()
            if text:
                lines.append(text)
        elif child.tag == qn("w:tbl"):
            for row in Table(child, document).rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    lines.append(" | ".join(cells))
    return "\n".join(lines)


def split_synthesis(text: str) -> dict[int, str]:
    """Split a notebook on 'Соединение N' or 'Образец N'. Lower case in the body does not start a section."""

    parts = re.split(r"(?m)^(?:Соединени[ея]|Образец)\s*№?\s*(\d+)\b[ \t]*[.:]?[ \t]*", text)
    found = {}
    for index in range(1, len(parts) - 1, 2):
        found[int(parts[index])] = parts[index + 1].strip()
    return found


def lcms_mass(block: str) -> float | None:
    """Last protonated mass in the block. Notebooks write it as [M+H]+ or as m/z (M+H)."""

    patterns = (
        re.compile(r"(?:\[M\+H\]|\(M\+H\))\s*[⁺+]?\s*[:=]?\s*([0-9]+[,.][0-9]+)", re.I),
        re.compile(r"m/z\s*([0-9]+[,.][0-9]+)\s*(?:\(|\[)?\s*M\+H", re.IGNORECASE),
    )
    found = []
    for pattern in patterns:
        for match in pattern.finditer(block):
            found.append((match.end(), match.group(1)))
    if not found:
        return None
    return float(sorted(found)[-1][1].replace(",", "."))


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
