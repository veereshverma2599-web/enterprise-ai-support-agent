"""Composition root: builds every component once and connects them."""

import logging
import sqlite3
from collections.abc import Callable

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver

from app.agents.graph import SupportGraph
from app.agents.router import Router
from app.agents.tools import build_tools
from app.core.config import Settings
from app.db.seed import seed_database
from app.db.session import Database
from app.evaluation.runner import Evaluator
from app.ingestion.pipeline import IngestionPipeline
from app.llm.factory import build_llm
from app.rag.service import RAGService
from app.retrieval.embeddings import build_embedder
from app.retrieval.reranker import build_reranker
from app.retrieval.retriever import HybridRetriever
from app.retrieval.vector_store import VectorStore
from app.services.approvals import ApprovalService
from app.services.chat import ChatService
from app.services.it_operations import ITOperationsService
from app.services.tickets import TicketService

logger = logging.getLogger(__name__)


def _build_checkpointer(settings: Settings) -> tuple[BaseCheckpointSaver, Callable[[], None]]:
    """Conversation state lives next to the business data: PostgreSQL or SQLite."""
    if settings.is_postgres:
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        pool = ConnectionPool(
            settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1),
            min_size=1,
            max_size=10,
            open=True,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        )
        saver = PostgresSaver(pool)
        saver.setup()
        return saver, pool.close

    from langgraph.checkpoint.sqlite import SqliteSaver

    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        settings.storage_dir / "checkpoints.db", check_same_thread=False, timeout=10
    )
    saver = SqliteSaver(connection)
    saver.setup()
    return saver, connection.close


class Container:
    def __init__(self, settings: Settings, llm: BaseChatModel | None = None) -> None:
        """``llm`` replaces the configured model, which is useful in tests."""
        self.settings = settings
        self.db = Database(settings.database_url)
        self.db.create_schema()

        self.store = VectorStore(settings.storage_dir / "chroma", build_embedder(settings))
        self.retriever = HybridRetriever(
            self.store,
            build_reranker(settings),
            candidates=settings.retrieval_candidates,
            top_k=settings.retrieval_top_k,
            rrf_k=settings.rrf_k,
            min_relevance=settings.min_relevance,
        )
        self.ingestion = IngestionPipeline(
            self.db, self.retriever, settings.chunk_size, settings.chunk_overlap
        )

        use_llm_router = llm is not None or settings.llm_provider != "local"
        llm = llm or build_llm(settings)
        self.router = Router(llm if use_llm_router else None)
        self.rag = RAGService(self.retriever, llm)

        self.tickets = TicketService(self.db)
        self.it = ITOperationsService(self.db)
        self.approvals = ApprovalService(self.db, settings.allow_self_approval)

        checkpointer, self._close_checkpointer = _build_checkpointer(settings)
        graph = SupportGraph(
            llm=llm,
            router=self.router,
            tools=build_tools(self.retriever, self.tickets, self.it),
            approvals=self.approvals,
            max_steps=settings.max_agent_steps,
            history_turns=settings.history_turns,
        ).compile(checkpointer)
        self.graph = graph
        self.chat = ChatService(self.db, graph, self.approvals)
        self.evaluator = Evaluator(
            settings.data_dir / "eval" / "golden.jsonl", self.retriever, self.router, self.rag
        )

    def bootstrap(self) -> None:
        """Load the demo data. It is safe to run on every start."""
        seed_database(self.db, self.settings.data_dir / "seed")
        counts = self.ingestion.ingest_directory(self.settings.data_dir / "documents")
        logger.info("Knowledge base ready", extra={**counts, "chunks": self.store.count()})

    def close(self) -> None:
        self._close_checkpointer()
        self.db.close()
