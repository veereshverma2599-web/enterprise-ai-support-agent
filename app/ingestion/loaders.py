"""Turn PDF, Markdown and text bytes into plain text pages."""

import io
from dataclasses import dataclass
from pathlib import PurePath

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.core.exceptions import InvalidInputError

SUPPORTED_EXTENSIONS = {".pdf", ".md", ".txt"}


@dataclass(frozen=True)
class Page:
    text: str
    number: int | None = None  # 1-based for PDFs, None for text files


@dataclass(frozen=True)
class LoadedDocument:
    filename: str
    extension: str
    pages: list[Page]
    properties: dict[str, str]


def safe_filename(name: str) -> str:
    """Drop any directory part that a client may send."""
    cleaned = PurePath(name.replace("\\", "/")).name.strip()
    if not cleaned or len(cleaned) > 255:
        raise InvalidInputError("The file name is missing or too long")
    return cleaned


def load_document(filename: str, content: bytes) -> LoadedDocument:
    filename = safe_filename(filename)
    extension = PurePath(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        supported = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise InvalidInputError(f"Unsupported file type {extension!r}. Supported: {supported}")

    properties: dict[str, str] = {}
    if extension == ".pdf":
        try:
            reader = PdfReader(io.BytesIO(content))
            pages = [
                Page(page.extract_text() or "", number)
                for number, page in enumerate(reader.pages, start=1)
            ]
            info = reader.metadata
        except (PyPdfError, ValueError, KeyError) as exc:
            raise InvalidInputError("The PDF is damaged or password protected") from exc
        if info:
            fields = {"title": info.title, "author": info.author, "keywords": info.get("/Keywords")}
            properties = {k: str(v) for k, v in fields.items() if v}
    else:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise InvalidInputError("Text files must be UTF-8 encoded") from exc
        pages = [Page(text.replace("\r\n", "\n"))]

    if not any(p.text.strip() for p in pages):
        raise InvalidInputError("The document has no extractable text (scanned PDFs need OCR)")
    return LoadedDocument(filename, extension, pages, properties)
