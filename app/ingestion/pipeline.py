"""Ingestion pipeline: load, extract metadata, chunk, embed, store, register."""

import hashlib
import logging
import threading
from pathlib import Path

from sqlalchemy import select

from app.core.exceptions import NotFoundError
from app.core.security import Principal
from app.db.models import DocumentRecord
from app.db.session import Database
from app.ingestion.chunker import chunk_document
from app.ingestion.loaders import SUPPORTED_EXTENSIONS, load_document, safe_filename
from app.ingestion.metadata import extract_metadata
from app.retrieval.retriever import HybridRetriever
from app.retrieval.vector_store import StoredChunk
from app.schemas import DocumentOut

logger = logging.getLogger(__name__)


def _to_out(row: DocumentRecord) -> DocumentOut:
    return DocumentOut.model_validate(row, from_attributes=True)


class IngestionPipeline:
    def __init__(
        self, db: Database, retriever: HybridRetriever, chunk_size: int, chunk_overlap: int
    ) -> None:
        self._db = db
        self._retriever = retriever
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap
        self._lock = threading.Lock()

    def ingest(
        self, filename: str, content: bytes, access: str | None = None
    ) -> tuple[DocumentOut, str]:
        """Index one document. The file name is its identity: a new upload replaces the old one."""
        filename = safe_filename(filename)
        document_id = hashlib.sha256(filename.lower().encode()).hexdigest()[:16]
        # Settings that change the stored chunks are part of the checksum.
        fingerprint = f"{self._chunk_size}:{self._chunk_overlap}:{access or ''}:".encode()
        checksum = hashlib.sha256(fingerprint + content).hexdigest()

        with self._lock:
            with self._db.session() as session:
                existing = session.get(DocumentRecord, document_id)
                if (
                    existing
                    and existing.checksum == checksum
                    and self._retriever.store.count(document_id) == existing.chunk_count
                ):
                    return _to_out(existing), "unchanged"

            loaded, meta = extract_metadata(load_document(filename, content), access)
            chunks = chunk_document(loaded, self._chunk_size, self._chunk_overlap)
            stored = [
                StoredChunk(
                    chunk_id=f"{document_id}-{c.index:04d}",
                    document_id=document_id,
                    title=meta.title,
                    filename=filename,
                    category=meta.category,
                    access=meta.access,
                    section=c.section,
                    page=c.page,
                    text=c.text,
                )
                for c in chunks
            ]
            self._retriever.replace_document(document_id, stored)

            with self._db.session() as session:
                row = session.merge(
                    DocumentRecord(
                        id=document_id,
                        filename=filename,
                        title=meta.title,
                        category=meta.category,
                        access=meta.access,
                        checksum=checksum,
                        chunk_count=len(stored),
                        meta={
                            "keywords": meta.keywords,
                            "pages": len(loaded.pages),
                            **meta.extra,
                        },
                    )
                )
                session.flush()
                result = _to_out(row)
        logger.info("Document indexed", extra={"file": filename, "chunks": len(stored)})
        return result, "indexed"

    def ingest_directory(self, directory: Path) -> dict[str, int]:
        counts = {"indexed": 0, "unchanged": 0, "failed": 0}
        for path in sorted(directory.iterdir()):
            if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            try:
                _, status = self.ingest(path.name, path.read_bytes())
                counts[status] += 1
            except Exception:
                # One bad file must not block the rest of the corpus.
                logger.exception("Document could not be indexed", extra={"file": path.name})
                counts["failed"] += 1
        return counts

    def list(self, principal: Principal) -> list[DocumentOut]:
        query = (
            select(DocumentRecord)
            .where(DocumentRecord.access.in_(principal.document_access))
            .order_by(DocumentRecord.title)
        )
        with self._db.session() as session:
            return [_to_out(r) for r in session.scalars(query)]

    def delete(self, document_id: str) -> None:
        with self._lock, self._db.session() as session:
            row = session.get(DocumentRecord, document_id)
            if row is None:
                raise NotFoundError("Document was not found")
            self._retriever.replace_document(document_id, [])
            session.delete(row)
