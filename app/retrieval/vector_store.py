"""ChromaDB persistence for chunks and their embeddings."""

import re
from dataclasses import asdict, dataclass
from pathlib import Path

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.retrieval.embeddings import Embedder

_BATCH = 256


@dataclass(frozen=True)
class StoredChunk:
    chunk_id: str
    document_id: str
    title: str
    filename: str
    category: str
    access: str
    section: str
    page: int | None
    text: str

    @property
    def indexed_text(self) -> str:
        """Title and section give short chunks the context that search needs."""
        return "\n".join(filter(None, (self.title, self.section, self.text)))


def _to_metadata(chunk: StoredChunk) -> dict:
    data = asdict(chunk)
    del data["chunk_id"], data["text"]
    data["page"] = chunk.page or 0  # Chroma metadata cannot hold None.
    return data


def _from_row(chunk_id: str, text: str, metadata: dict) -> StoredChunk:
    fields = {**metadata, "page": metadata["page"] or None}
    return StoredChunk(chunk_id=chunk_id, text=text, **fields)


class VectorStore:
    def __init__(self, path: Path, embedder: Embedder) -> None:
        path.mkdir(parents=True, exist_ok=True)
        self._embedder = embedder
        self._client = chromadb.PersistentClient(
            path=str(path), settings=ChromaSettings(anonymized_telemetry=False)
        )
        # One collection per embedding model: vectors of different models cannot be mixed.
        slug = re.sub(r"[^a-z0-9]+", "-", embedder.name.lower()).strip("-")[-50:].strip("-")
        self._collection = self._client.get_or_create_collection(
            name=f"kb-{slug}", metadata={"hnsw:space": "cosine"}, embedding_function=None
        )

    def replace_document(self, document_id: str, chunks: list[StoredChunk]) -> None:
        # Embed first: if that fails, the previous version stays searchable.
        vectors = self._embedder.embed([c.indexed_text for c in chunks]) if chunks else []
        self._collection.delete(where={"document_id": document_id})
        for start in range(0, len(chunks), _BATCH):
            batch = chunks[start : start + _BATCH]
            self._collection.add(
                ids=[c.chunk_id for c in batch],
                documents=[c.text for c in batch],
                metadatas=[_to_metadata(c) for c in batch],
                embeddings=vectors[start : start + _BATCH],
            )

    def search(self, query: str, limit: int, where: dict) -> list[str]:
        """Return chunk ids, best match first."""
        total = self._collection.count()
        if total == 0:
            return []
        result = self._collection.query(
            query_embeddings=self._embedder.embed([query]),
            n_results=min(limit, total),
            where=where,
            include=["distances"],
        )
        return result["ids"][0]

    def all_chunks(self) -> list[StoredChunk]:
        rows = self._collection.get(include=["documents", "metadatas"])
        return [
            _from_row(i, d, m)
            for i, d, m in zip(rows["ids"], rows["documents"], rows["metadatas"], strict=True)
        ]

    def count(self, document_id: str | None = None) -> int:
        if document_id is None:
            return self._collection.count()
        return len(self._collection.get(where={"document_id": document_id}, include=[])["ids"])
