from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import ContainerDep, PrincipalDep
from app.core.security import Role
from app.schemas import (
    CommentCreate,
    Priority,
    TicketCreate,
    TicketOut,
    TicketStatus,
    TicketUpdate,
)

router = APIRouter(prefix="/tickets", tags=["Tickets"])


@router.post("", response_model=TicketOut, status_code=201, summary="Create a ticket")
def create_ticket(
    body: TicketCreate, container: ContainerDep, principal: PrincipalDep
) -> TicketOut:
    return container.tickets.create(principal, body)


@router.get("", response_model=list[TicketOut], summary="Search tickets")
def search_tickets(
    container: ContainerDep,
    principal: PrincipalDep,
    q: Annotated[str | None, Query(max_length=200)] = None,
    status: TicketStatus | None = None,
    priority: Priority | None = None,
    mine: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[TicketOut]:
    """Employees see their own tickets. Staff see all tickets, unless `mine` is true."""
    return container.tickets.search(
        principal, text=q, status=status, priority=priority, mine_only=mine, limit=limit
    )


@router.get("/{ticket_id}", response_model=TicketOut, summary="Get a ticket")
def get_ticket(ticket_id: str, container: ContainerDep, principal: PrincipalDep) -> TicketOut:
    return container.tickets.get(principal, ticket_id)


@router.patch("/{ticket_id}", response_model=TicketOut, summary="Update a ticket")
def update_ticket(
    ticket_id: str, body: TicketUpdate, container: ContainerDep, principal: PrincipalDep
) -> TicketOut:
    return container.tickets.update(principal, ticket_id, body)


@router.post(
    "/{ticket_id}/comments", response_model=TicketOut, status_code=201, summary="Add a comment"
)
def add_comment(
    ticket_id: str, body: CommentCreate, container: ContainerDep, principal: PrincipalDep
) -> TicketOut:
    return container.tickets.comment(principal, ticket_id, body.body)


@router.delete("/{ticket_id}", status_code=204, summary="Delete a ticket (admin)")
def delete_ticket(ticket_id: str, container: ContainerDep, principal: PrincipalDep) -> None:
    principal.require(Role.ADMIN)
    container.tickets.delete(principal, ticket_id)
