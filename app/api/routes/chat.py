"""Agent conversations and the human approval queue."""

from typing import Literal

from fastapi import APIRouter

from app.api.deps import ContainerDep, PrincipalDep
from app.core.exceptions import NotFoundError
from app.schemas import (
    ApprovalDecision,
    ApprovalOut,
    ChatRequest,
    ChatResponse,
    ConversationDetail,
    ConversationOut,
)

router = APIRouter()


@router.post("/chat", response_model=ChatResponse, tags=["Agent"], summary="Send a message")
def chat(body: ChatRequest, container: ContainerDep, principal: PrincipalDep) -> ChatResponse:
    """The supervisor picks a specialised agent, which may call tools.

    Status `awaiting_approval` means that a sensitive action is waiting for an approver.
    """
    return container.chat.send(principal, body.message, body.thread_id)


@router.get(
    "/conversations", response_model=list[ConversationOut], tags=["Agent"], summary="My chats"
)
def list_conversations(container: ContainerDep, principal: PrincipalDep) -> list[ConversationOut]:
    return container.chat.list(principal)


@router.get(
    "/conversations/{thread_id}",
    response_model=ConversationDetail,
    tags=["Agent"],
    summary="One of my chats with its messages",
)
def get_conversation(
    thread_id: str, container: ContainerDep, principal: PrincipalDep
) -> ConversationDetail:
    return container.chat.detail(principal, thread_id)


@router.get(
    "/approvals", response_model=list[ApprovalOut], tags=["Approvals"], summary="List requests"
)
def list_approvals(
    container: ContainerDep,
    principal: PrincipalDep,
    status: Literal["pending", "approved", "rejected", "executed", "failed"] | None = None,
) -> list[ApprovalOut]:
    """Approvers see every request. Other users see only their own."""
    return container.approvals.list(principal, status)


@router.get(
    "/approvals/{approval_id}",
    response_model=ApprovalOut,
    tags=["Approvals"],
    summary="One request",
)
def get_approval(approval_id: str, container: ContainerDep, principal: PrincipalDep) -> ApprovalOut:
    approval = container.approvals.get(approval_id)
    if not principal.can_approve and approval.requested_by != principal.user_id:
        raise NotFoundError("Approval request was not found")
    return approval


@router.post(
    "/approvals/{approval_id}/decision",
    response_model=ChatResponse,
    tags=["Approvals"],
    summary="Approve or reject",
)
def decide(
    approval_id: str, body: ApprovalDecision, container: ContainerDep, principal: PrincipalDep
) -> ChatResponse:
    """Needs the approver or admin role. The paused conversation continues at once."""
    return container.chat.decide(principal, approval_id, body.approved, body.note)
