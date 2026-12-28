"""Request and response models for the HTTP API."""

from datetime import UTC
from datetime import datetime as _datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, Field

# SQLite returns timestamps without a zone. They are always stored in UTC.
datetime = Annotated[_datetime, AfterValidator(lambda v: v if v.tzinfo else v.replace(tzinfo=UTC))]

Category = Literal["network", "email", "access", "hardware", "software", "security", "other"]
Priority = Literal["low", "medium", "high", "critical"]
TicketStatus = Literal["open", "in_progress", "resolved", "closed"]
AgentName = Literal["knowledge", "it_support", "ticket", "troubleshooting"]


# --- Health -----------------------------------------------------------------
class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    llm_provider: str
    checks: dict[str, str]


# --- Documents and retrieval ------------------------------------------------
class DocumentOut(BaseModel):
    id: str
    filename: str
    title: str
    category: str
    access: str
    chunk_count: int
    meta: dict[str, Any]
    updated_at: datetime


class IngestResponse(BaseModel):
    document: DocumentOut
    status: Literal["indexed", "unchanged"]


class SearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000, examples=["How do I set up the VPN?"])
    top_k: int | None = Field(default=None, ge=1, le=20)
    category: str | None = Field(default=None, max_length=50)


class SearchHitOut(BaseModel):
    chunk_id: str
    document_id: str
    title: str
    filename: str
    category: str
    access: str
    section: str
    page: int | None
    text: str
    score: float
    vector_rank: int | None
    bm25_rank: int | None


class SearchResponse(BaseModel):
    query: str
    hits: list[SearchHitOut]


class Citation(BaseModel):
    number: int
    title: str
    filename: str
    section: str
    page: int | None
    snippet: str


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000, examples=["What is the password policy?"])
    category: str | None = Field(default=None, max_length=50)


class AskResponse(BaseModel):
    answer: str
    citations: list[Citation]
    grounded: bool


class PipelineStage(BaseModel):
    name: Literal["vector", "bm25", "hybrid", "hybrid_rerank"]
    duration_ms: float
    hits: list[SearchHitOut]


class ExplainResponse(BaseModel):
    question: str
    stages: list[PipelineStage]
    min_relevance: float
    answer: AskResponse
    answer_ms: float


# --- Chat -------------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000, examples=["My VPN keeps disconnecting"])
    thread_id: str | None = Field(
        default=None, max_length=64, description="Omit it to start a new conversation."
    )


class ApprovalOut(BaseModel):
    id: str
    thread_id: str
    requested_by: str
    tool_name: str
    arguments: dict[str, Any]
    summary: str
    status: str
    decided_by: str | None
    decision_note: str
    created_at: datetime
    decided_at: datetime | None


class TraceStep(BaseModel):
    node: str
    detail: str
    duration_ms: float


class ChatResponse(BaseModel):
    thread_id: str
    status: Literal["completed", "awaiting_approval"]
    agent: AgentName
    answer: str
    citations: list[Citation] = []
    pending_approval: ApprovalOut | None = None
    trace: list[TraceStep] = []


class MessageOut(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ConversationOut(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class ApprovalDecision(BaseModel):
    approved: bool
    note: str = Field(default="", max_length=1000)


# --- Tickets ----------------------------------------------------------------
class TicketCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=3, max_length=5000)
    category: Category = "other"
    priority: Priority = "medium"


class TicketUpdate(BaseModel):
    status: TicketStatus | None = None
    priority: Priority | None = None
    resolution: str | None = Field(default=None, max_length=5000)


class CommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class CommentOut(BaseModel):
    author: str
    body: str
    created_at: datetime


class TicketOut(BaseModel):
    id: str
    title: str
    description: str
    category: str
    priority: str
    status: str
    requester: str
    assigned_team: str
    resolution: str
    created_at: datetime
    updated_at: datetime
    comments: list[CommentOut] = []


# --- Evaluation -------------------------------------------------------------
class EvaluationResponse(BaseModel):
    cases: int
    retrieval: dict[str, dict[str, float]]
    routing_accuracy: float
    answers: dict[str, float]
    failures: list[str]
