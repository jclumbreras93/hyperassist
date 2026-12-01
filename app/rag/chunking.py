"""Troceado consciente de la estructura Markdown.

Cada fragmento conserva la ruta de encabezados ("ITC-BT-25 > Circuitos > C3"), que
se antepone al texto al generar embeddings y se muestra en las citas.
"""

import re
from dataclasses import dataclass

HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")


@dataclass
class Chunk:
    text: str
    section: str
    index: int


def _split_long(text: str, size: int, overlap: int) -> list[str]:
    """Divide un bloque largo por párrafos y, si hace falta, por frases, con solapamiento."""
    if len(text) <= size:
        return [text]
    pieces = re.split(r"(?<=\n)\n+|(?<=[.;:])\s+", text)
    out, current = [], ""
    for piece in pieces:
        piece = piece.strip()
        if not piece:
            continue
        if current and len(current) + len(piece) + 1 > size:
            out.append(current.strip())
            current = current[-overlap:] + " " + piece if overlap else piece
        else:
            current = f"{current} {piece}" if current else piece
    if current.strip():
        out.append(current.strip())
    return out


def chunk_markdown(markdown: str, size: int = 900, overlap: int = 120) -> list[Chunk]:
    sections: list[tuple[str, str]] = []
    path: list[str] = []
    buffer: list[str] = []

    def flush() -> None:
        body = "\n".join(buffer).strip()
        if body:
            sections.append((" > ".join(path), body))
        buffer.clear()

    for line in markdown.splitlines():
        match = HEADING_RE.match(line)
        if match:
            flush()
            level = len(match.group(1))
            path[:] = path[: level - 1] + [match.group(2).strip()]
        else:
            buffer.append(line)
    flush()

    chunks: list[Chunk] = []
    for section, body in sections:
        for piece in _split_long(body, size, overlap):
            chunks.append(Chunk(text=piece, section=section, index=len(chunks)))
    return chunks
