"""Structure-aware chunking.

Text is first split at headings, so a chunk never mixes two topics. Only sections that
are longer than the limit are split further, at paragraph or sentence boundaries.
"""

import re
from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.ingestion.loaders import LoadedDocument

_MARKDOWN_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
# PDFs and text files: "3. Reporting an incident" or "4.2 Hotel costs" on a line of its own.
_NUMBERED_HEADING = re.compile(r"^\d+(?:\.\d+)*\.?\s+[A-Z][^.!?:;]{2,70}$")


@dataclass(frozen=True)
class Chunk:
    index: int
    text: str
    section: str
    page: int | None


@dataclass
class _Section:
    path: str
    page: int | None
    lines: list[str]


def _is_list_item(lines: list[str], position: int) -> bool:
    """A numbered line directly next to another one is a list step, not a heading."""
    neighbours = [lines[i] for i in (position - 1, position + 1) if 0 <= i < len(lines)]
    return any(re.match(r"^\d+(?:\.\d+)*\.?\s", n) for n in neighbours)


def _sections(document: LoadedDocument) -> list[_Section]:
    sections: list[_Section] = []
    is_markdown = document.extension == ".md"
    stack: dict[int, str] = {}
    path = ""
    for page in document.pages:
        # A section that continues on a new page starts a new entry, to keep page numbers exact.
        current = _Section(path, page.number, [])
        sections.append(current)
        in_code = False
        lines = page.text.split("\n")
        for position, raw in enumerate(lines):
            line = raw.rstrip()
            if is_markdown and line.startswith("```"):
                in_code = not in_code
            heading = None
            if is_markdown and not in_code and (match := _MARKDOWN_HEADING.match(line)):
                level = len(match[1])
                stack = {k: v for k, v in stack.items() if k < level}
                stack[level] = match[2]
                # The level 1 heading is the document title, which is stored separately.
                heading = " > ".join(v for k, v in sorted(stack.items()) if k > 1)
            elif (
                not is_markdown
                and _NUMBERED_HEADING.match(line)
                and not _is_list_item(lines, position)
            ):
                heading = line
            if heading is None:
                current.lines.append(line)
            else:
                path = heading
                current = _Section(path, page.number, [])
                sections.append(current)
    return sections


def chunk_document(document: LoadedDocument, chunk_size: int, chunk_overlap: int) -> list[Chunk]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
        keep_separator="end",
    )
    chunks: list[Chunk] = []
    for section in _sections(document):
        body = re.sub(r"\n{3,}", "\n\n", "\n".join(section.lines)).strip()
        if not body:
            continue
        for piece in splitter.split_text(body):
            chunks.append(Chunk(len(chunks), piece.strip(), section.path, section.page))
    return chunks
