"""Document management, search and direct RAG answers."""

import time
from dataclasses import asdict
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, UploadFile

from app.api.deps import ContainerDep, PrincipalDep
from app.core.exceptions import PayloadTooLargeError
from app.core.security import Role
from app.evaluation.runner import MODES
from app.retrieval.retriever import Hit
from app.schemas import (
    AskRequest,
    AskResponse,
    DocumentOut,
    ExplainResponse,
    IngestResponse,
    PipelineStage,
    SearchHitOut,
    SearchRequest,
    SearchResponse,
)

router = APIRouter(tags=["Knowledge base"])


def _hit_out(hit: Hit) -> SearchHitOut:
    return SearchHitOut(
        **asdict(hit.chunk),
        score=hit.score,
        vector_rank=hit.vector_rank,
        bm25_rank=hit.bm25_rank,
    )


@router.post(
    "/documents", response_model=IngestResponse, status_code=201, summary="Upload a document"
)
def upload_document(
    container: ContainerDep,
    principal: PrincipalDep,
    file: Annotated[UploadFile, File(description="PDF, Markdown or UTF-8 text")],
    access: Annotated[
        Literal["all", "staff"] | None,
        Form(description="Who may read it. Defaults to the value in the document, or 'all'."),
    ] = None,
) -> IngestResponse:
    """Index a document. A file with the same name replaces the earlier version."""
    principal.require(Role.AGENT, Role.ADMIN)
    limit = container.settings.max_upload_mb * 1024 * 1024
    content = file.file.read(limit + 1)
    if len(content) > limit:
        raise PayloadTooLargeError(f"The file is larger than {container.settings.max_upload_mb} MB")
    document, status = container.ingestion.ingest(file.filename or "", content, access)
    return IngestResponse(document=document, status=status)


@router.get("/documents", response_model=list[DocumentOut], summary="List readable documents")
def list_documents(container: ContainerDep, principal: PrincipalDep) -> list[DocumentOut]:
    return container.ingestion.list(principal)


@router.delete("/documents/{document_id}", status_code=204, summary="Delete a document")
def delete_document(document_id: str, container: ContainerDep, principal: PrincipalDep) -> None:
    principal.require(Role.ADMIN)
    container.ingestion.delete(document_id)


@router.post("/search", response_model=SearchResponse, summary="Hybrid search with reranking")
def search(body: SearchRequest, container: ContainerDep, principal: PrincipalDep) -> SearchResponse:
    hits = container.retriever.search(
        body.query, access=principal.document_access, top_k=body.top_k, category=body.category
    )
    return SearchResponse(
        query=body.query,
        hits=[_hit_out(h) for h in hits],
    )


@router.post(
    "/ask", response_model=AskResponse, summary="Answer from the documents, with citations"
)
def ask(body: AskRequest, container: ContainerDep, principal: PrincipalDep) -> AskResponse:
    return container.rag.ask(principal, body.question, body.category)


@router.post(
    "/rag/explain", response_model=ExplainResponse, summary="Show every stage of the RAG pipeline"
)
def explain(body: AskRequest, container: ContainerDep, principal: PrincipalDep) -> ExplainResponse:
    """Runs each retrieval stage separately, so it is slower than `/ask`. For demos and tuning."""
    stages: list[PipelineStage] = []
    hits: list[Hit] = []
    for mode in MODES:
        started = time.perf_counter()
        hits = container.retriever.search(
            body.question, access=principal.document_access, category=body.category, mode=mode
        )
        elapsed = round((time.perf_counter() - started) * 1000, 1)
        stages.append(
            PipelineStage(name=mode, duration_ms=elapsed, hits=[_hit_out(h) for h in hits])
        )
    started = time.perf_counter()
    answer = container.rag.answer(body.question, hits)
    return ExplainResponse(
        question=body.question,
        stages=stages,
        min_relevance=container.settings.min_relevance,
        answer=answer,
        answer_ms=round((time.perf_counter() - started) * 1000, 1),
    )
