"""Conversations: runs the agent graph and resumes it after an approval decision."""

import logging
import threading
from collections import defaultdict

from langchain_core.messages import HumanMessage
from langgraph.types import Command
from sqlalchemy import select

from app.agents.graph import final_reply, split_turns
from app.core.exceptions import ConflictError, NotFoundError
from app.core.security import Principal
from app.db.models import Conversation, utcnow
from app.db.session import Database
from app.llm.factory import message_text
from app.schemas import (
    ChatResponse,
    ConversationDetail,
    ConversationOut,
    MessageOut,
)
from app.services.approvals import ApprovalService

logger = logging.getLogger(__name__)


class ChatService:
    def __init__(self, db: Database, graph, approvals: ApprovalService) -> None:
        self._db = db
        self._graph = graph
        self._approvals = approvals
        # Serialises turns of one conversation inside this process.
        self._locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)

    @staticmethod
    def _config(thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": 60}

    def _pending_approval_id(self, thread_id: str) -> str | None:
        interrupts = self._graph.get_state(self._config(thread_id)).interrupts
        return interrupts[0].value["approval_id"] if interrupts else None

    def _open_conversation(self, principal: Principal, thread_id: str | None, text: str) -> str:
        with self._db.session() as session:
            if thread_id is None:
                row = Conversation(user_id=principal.user_id, title=text.strip()[:80])
                session.add(row)
                session.flush()
                return row.id
            row = session.get(Conversation, thread_id)
            if row is None or row.user_id != principal.user_id:
                raise NotFoundError("Conversation was not found")
            row.updated_at = utcnow()
            return row.id

    def send(self, principal: Principal, text: str, thread_id: str | None) -> ChatResponse:
        thread_id = self._open_conversation(principal, thread_id, text)
        with self._locks[thread_id]:
            if approval_id := self._pending_approval_id(thread_id):
                raise ConflictError(
                    f"This conversation is waiting for the approval request {approval_id}"
                )
            state = {
                "messages": [HumanMessage(text)],
                "user": {"user_id": principal.user_id, "role": principal.role.value},
                "thread_id": thread_id,
            }
            self._graph.invoke(state, self._config(thread_id))
            return self._response(thread_id)

    def decide(
        self, principal: Principal, approval_id: str, approved: bool, note: str
    ) -> ChatResponse:
        """Record the decision and let the paused conversation continue."""
        thread_id = self._approvals.get(approval_id).thread_id
        with self._locks[thread_id]:
            self._approvals.claim(principal, approval_id, approved, note)
            decision = {"approved": approved, "note": note, "by": principal.user_id}
            try:
                self._graph.invoke(Command(resume=decision), self._config(thread_id))
            except Exception:
                if self._pending_approval_id(thread_id) == approval_id:
                    self._approvals.release(approval_id)
                raise
            return self._response(thread_id)

    def _response(self, thread_id: str) -> ChatResponse:
        state = self._graph.get_state(self._config(thread_id)).values
        common = {"thread_id": thread_id, "agent": state["agent"], "trace": state["trace"]}
        if approval_id := self._pending_approval_id(thread_id):
            approval = self._approvals.get(approval_id)
            return ChatResponse(
                **common,
                status="awaiting_approval",
                answer=f"This action needs approval before I can continue: {approval.summary}.",
                pending_approval=approval,
            )
        return ChatResponse(
            **common,
            status="completed",
            answer=message_text(state["messages"][-1]),
            citations=state["citations"],
        )

    def list(self, principal: Principal) -> list[ConversationOut]:
        query = (
            select(Conversation)
            .where(Conversation.user_id == principal.user_id)
            .order_by(Conversation.updated_at.desc())
            .limit(100)
        )
        with self._db.session() as session:
            return [
                ConversationOut.model_validate(r, from_attributes=True)
                for r in session.scalars(query)
            ]

    def detail(self, principal: Principal, thread_id: str) -> ConversationDetail:
        with self._db.session() as session:
            row = session.get(Conversation, thread_id)
            if row is None or row.user_id != principal.user_id:
                raise NotFoundError("Conversation was not found")
            summary = ConversationOut.model_validate(row, from_attributes=True)
        state = self._graph.get_state(self._config(thread_id)).values
        messages: list[MessageOut] = []
        for turn in split_turns(state.get("messages", [])):
            messages.append(MessageOut(role="user", content=str(turn[0].content)))
            if reply := final_reply(turn):
                messages.append(MessageOut(role="assistant", content=message_text(reply)))
        return ConversationDetail(**summary.model_dump(), messages=messages)
