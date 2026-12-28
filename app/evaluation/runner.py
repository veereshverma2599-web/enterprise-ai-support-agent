"""Offline evaluation of retrieval, routing and answers against a golden data set."""

import json
from pathlib import Path
from statistics import fmean

from pydantic import BaseModel

from app.agents.router import Router
from app.core.security import Principal, Role
from app.rag.service import RAGService
from app.retrieval.retriever import Hit, HybridRetriever, Mode
from app.schemas import AgentName, EvaluationResponse

MODES: tuple[Mode, ...] = ("vector", "bm25", "hybrid", "hybrid_rerank")
EVAL_USER = Principal("evaluation", Role.EMPLOYEE)


class GoldenCase(BaseModel):
    question: str
    agent: AgentName
    # Retrieval and answer checks run only for cases that name a source document.
    document: str | None = None
    section: str = ""
    must_contain: list[str] = []
    unanswerable: bool = False


def load_cases(path: Path) -> list[GoldenCase]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [GoldenCase.model_validate(json.loads(line)) for line in lines if line.strip()]


def first_relevant_rank(hits: list[Hit], case: GoldenCase) -> int | None:
    for rank, hit in enumerate(hits, start=1):
        if hit.chunk.filename == case.document and case.section in hit.chunk.section:
            return rank
    return None


def retrieval_metrics(ranks: list[int | None]) -> dict[str, float]:
    return {
        "hit_at_1": round(fmean(r == 1 for r in ranks), 3),
        "hit_at_4": round(fmean(r is not None for r in ranks), 3),
        "mrr": round(fmean(1 / r if r else 0.0 for r in ranks), 3),
    }


def _mean(values: list[float]) -> float:
    return round(fmean(values), 3) if values else 0.0


class Evaluator:
    def __init__(
        self, path: Path, retriever: HybridRetriever, router: Router, rag: RAGService
    ) -> None:
        self._path = path
        self._retriever = retriever
        self._router = router
        self._rag = rag

    def run(self) -> EvaluationResponse:
        cases = load_cases(self._path)
        failures: list[str] = []

        routed = []
        for case in cases:
            agent, _ = self._router.route(case.question, None)
            routed.append(float(agent == case.agent))
            if agent != case.agent:
                failures.append(f"routing: {case.question!r} -> {agent}, expected {case.agent}")

        answerable = [c for c in cases if c.document]
        retrieval = {}
        hits: list[list[Hit]] = []
        for mode in MODES:
            hits = [
                self._retriever.search(
                    c.question, access=EVAL_USER.document_access, top_k=4, mode=mode
                )
                for c in answerable
            ]
            ranks = [first_relevant_rank(h, c) for h, c in zip(hits, answerable, strict=True)]
            retrieval[mode] = retrieval_metrics(ranks)

        facts, cited = [], []
        # The last mode is the one that production uses, so its passages are reused here.
        for case, passages in zip(answerable, hits, strict=True):
            reply = self._rag.answer(case.question, passages)
            text = reply.answer.lower()
            found = [term.lower() in text for term in case.must_contain]
            facts.append(fmean(found) if found else 1.0)
            cited.append(float(any(c.filename == case.document for c in reply.citations)))
            if not all(found):
                missing = [t for t, ok in zip(case.must_contain, found, strict=True) if not ok]
                failures.append(f"answer: {case.question!r} is missing {missing}")
            if not cited[-1]:
                failures.append(f"citation: {case.question!r} does not cite {case.document}")

        refused = []
        for case in (c for c in cases if c.unanswerable):
            reply = self._rag.ask(EVAL_USER, case.question)
            refused.append(float(not reply.grounded))
            if reply.grounded:
                failures.append(f"refusal: {case.question!r} was answered from the sources")

        return EvaluationResponse(
            cases=len(cases),
            retrieval=retrieval,
            routing_accuracy=_mean(routed),
            answers={
                "fact_recall": _mean(facts),
                "citation_accuracy": _mean(cited),
                "refusal_accuracy": _mean(refused),
            },
            failures=failures,
        )
