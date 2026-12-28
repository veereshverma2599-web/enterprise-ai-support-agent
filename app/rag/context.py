"""Numbered source blocks for prompts, and validation of the citations in answers."""

import html
import re

from app.retrieval.retriever import Hit
from app.schemas import Citation

NO_RESULTS = "NO_RESULTS: the knowledge base has no relevant passage for this query."

_MARKER = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
_SOURCE = re.compile(
    r'<source id="(\d+)" title="([^"]*)" section="([^"]*)">\n(.*?)\n</source>', re.DOTALL
)


def add_sources(existing: list[dict], hits: list[Hit]) -> tuple[list[dict], list[dict]]:
    """Number new hits after the existing ones. A chunk that was seen before keeps its number.

    Returns (all sources of this turn, the sources that belong to these hits).
    """
    sources = list(existing)
    by_chunk = {s["chunk_id"]: s for s in sources}
    selected = []
    for hit in hits:
        source = by_chunk.get(hit.chunk.chunk_id)
        if source is None:
            source = {
                "number": len(sources) + 1,
                "chunk_id": hit.chunk.chunk_id,
                "title": hit.chunk.title,
                "filename": hit.chunk.filename,
                "section": hit.chunk.section,
                "page": hit.chunk.page,
                "text": hit.chunk.text,
            }
            sources.append(source)
            by_chunk[hit.chunk.chunk_id] = source
        selected.append(source)
    return sources, selected


def format_sources(sources: list[dict]) -> str:
    """Escaping keeps document text from closing its block and posing as instructions."""
    if not sources:
        return NO_RESULTS
    return "\n".join(
        f'<source id="{s["number"]}" title="{html.escape(s["title"])}" '
        f'section="{html.escape(s["section"])}">\n{html.escape(s["text"], quote=False)}\n</source>'
        for s in sources
    )


def parse_sources(text: str) -> list[dict]:
    return [
        {
            "number": int(number),
            "title": html.unescape(title),
            "section": html.unescape(section),
            "text": html.unescape(body),
        }
        for number, title, section, body in _SOURCE.findall(text)
    ]


def resolve_citations(answer: str, sources: list[dict]) -> tuple[str, list[Citation]]:
    """Remove markers that point to no source, and list the sources that were cited."""
    by_number = {s["number"]: s for s in sources}
    cited: list[int] = []

    def clean(match: re.Match) -> str:
        valid = [n for n in map(int, match[1].split(",")) if n in by_number]
        cited.extend(n for n in valid if n not in cited)
        return "".join(f"[{n}]" for n in valid)

    cleaned = _MARKER.sub(clean, answer)
    if cleaned != answer:
        cleaned = re.sub(r" +([.,;:])", r"\1", cleaned)
    citations = [
        Citation(
            number=n,
            title=by_number[n]["title"],
            filename=by_number[n]["filename"],
            section=by_number[n]["section"],
            page=by_number[n]["page"],
            snippet=by_number[n]["text"][:240],
        )
        for n in sorted(cited)
    ]
    return cleaned.strip(), citations
