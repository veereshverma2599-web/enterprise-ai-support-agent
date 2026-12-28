"""Second-stage scoring. Every reranker returns relevance values between 0 and 1."""

import math
from typing import Protocol

from app.core.config import Settings
from app.retrieval.text import tokenize


class Reranker(Protocol):
    def score(self, query: str, texts: list[str]) -> list[float]: ...


class CrossEncoderReranker:
    """Reads query and passage together: slower than embeddings, but far more precise."""

    def __init__(self, model_name: str) -> None:
        from sentence_transformers import CrossEncoder  # Slow import, load on demand.
        from torch.nn import Sigmoid

        self._model = CrossEncoder(model_name)
        self._activation = Sigmoid()

    def score(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        scores = self._model.predict(
            [(query, t) for t in texts], activation_fn=self._activation, show_progress_bar=False
        )
        return [float(s) for s in scores]


class LexicalReranker:
    """Share of query terms in the passage, weighted by rarity among the candidates."""

    def score(self, query: str, texts: list[str]) -> list[float]:
        terms = set(tokenize(query))
        token_sets = [set(tokenize(t)) for t in texts]
        if not terms:
            return [0.0] * len(texts)
        weights = {
            t: math.log(1 + (len(texts) + 1) / (1 + sum(t in s for s in token_sets))) for t in terms
        }
        total = sum(weights.values())
        return [sum(w for t, w in weights.items() if t in s) / total for s in token_sets]


def build_reranker(settings: Settings) -> Reranker:
    if settings.reranker_provider == "lexical":
        return LexicalReranker()
    return CrossEncoderReranker(settings.reranker_model)
