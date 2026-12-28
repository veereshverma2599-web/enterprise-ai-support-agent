"""Hybrid retrieval: vector search + BM25, fused by rank, then reranked."""

import logging
import threading
from dataclasses import dataclass
from typing import Literal

from rank_bm25 import BM25Plus

from app.retrieval.reranker import Reranker
from app.retrieval.text import tokenize
from app.retrieval.vector_store import StoredChunk, VectorStore

logger = logging.getLogger(__name__)

Mode = Literal["vector", "bm25", "hybrid", "hybrid_rerank"]


@dataclass(frozen=True)
class Hit:
    chunk: StoredChunk
    score: float
    vector_rank: int | None
    bm25_rank: int | None


@dataclass(frozen=True)
class _KeywordIndex:
    """Immutable snapshot, so that a search never sees a half-built index."""

    chunks: dict[str, StoredChunk]
    ids: list[str]
    tokens: list[set[str]]
    bm25: BM25Plus | None


def reciprocal_rank_fusion(rankings: list[list[str]], k: int) -> dict[str, float]:
    """Score = sum of 1 / (k + rank). It needs no score calibration between retrievers."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return scores


class HybridRetriever:
    def __init__(
        self,
        store: VectorStore,
        reranker: Reranker,
        *,
        candidates: int = 20,
        top_k: int = 4,
        rrf_k: int = 60,
        min_relevance: float = 0.005,
    ) -> None:
        self.store = store
        self._reranker = reranker
        self._candidates = candidates
        self._top_k = top_k
        self._rrf_k = rrf_k
        self._min_relevance = min_relevance
        self._lock = threading.Lock()
        self._index = self._build_index()

    def _build_index(self) -> _KeywordIndex:
        chunks = self.store.all_chunks()
        corpus = [tokenize(c.indexed_text) for c in chunks]
        return _KeywordIndex(
            chunks={c.chunk_id: c for c in chunks},
            ids=[c.chunk_id for c in chunks],
            tokens=[set(t) for t in corpus],
            bm25=BM25Plus(corpus) if any(corpus) else None,
        )

    def replace_document(self, document_id: str, chunks: list[StoredChunk]) -> None:
        with self._lock:
            self.store.replace_document(document_id, chunks)
            self._index = self._build_index()

    def _keyword_search(
        self, index: _KeywordIndex, query: str, access: list[str], category: str | None
    ) -> list[str]:
        terms = tokenize(query)
        if index.bm25 is None or not terms:
            return []
        scores = index.bm25.get_scores(terms)
        matches = []
        for i, chunk_id in enumerate(index.ids):
            chunk = index.chunks[chunk_id]
            if chunk.access not in access or (category and chunk.category != category):
                continue
            # BM25Plus gives every chunk a positive floor, so require a shared term.
            if index.tokens[i].intersection(terms):
                matches.append((scores[i], chunk_id))
        matches.sort(key=lambda m: (-m[0], m[1]))
        return [chunk_id for _, chunk_id in matches[: self._candidates]]

    def search(
        self,
        query: str,
        *,
        access: list[str],
        top_k: int | None = None,
        category: str | None = None,
        mode: Mode = "hybrid_rerank",
    ) -> list[Hit]:
        index = self._index
        limit = top_k or self._top_k
        category = category.lower() if category else None

        vector_ids: list[str] = []
        if mode != "bm25":
            filters: list[dict] = [{"access": {"$in": access}}]
            if category:
                filters.append({"category": category})
            where = filters[0] if len(filters) == 1 else {"$and": filters}
            found = self.store.search(query, self._candidates, where)
            vector_ids = [i for i in found if i in index.chunks]
        keyword_ids = (
            self._keyword_search(index, query, access, category) if mode != "vector" else []
        )

        fused = reciprocal_rank_fusion([vector_ids, keyword_ids], self._rrf_k)
        ranked = sorted(fused.items(), key=lambda item: (-item[1], item[0]))[: self._candidates]
        if mode == "hybrid_rerank":
            texts = [index.chunks[i].indexed_text for i, _ in ranked]
            scores = self._reranker.score(query, texts)
            rescored = [(i, s) for (i, _), s in zip(ranked, scores, strict=True)]
            ranked = sorted(rescored, key=lambda item: -item[1])
            ranked = [item for item in ranked if item[1] >= self._min_relevance]

        vector_rank = {i: r for r, i in enumerate(vector_ids, start=1)}
        keyword_rank = {i: r for r, i in enumerate(keyword_ids, start=1)}
        hits = [
            Hit(index.chunks[i], round(s, 4), vector_rank.get(i), keyword_rank.get(i))
            for i, s in ranked[:limit]
        ]
        logger.debug("Search finished", extra={"mode": mode, "hits": len(hits)})
        return hits
