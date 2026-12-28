"""Ticket operations. Employees see only their own tickets; staff see all of them."""

import re

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import ForbiddenError, InvalidInputError, NotFoundError
from app.core.security import Principal
from app.db.models import TICKET_OFFSET, TICKET_PREFIX, Ticket, TicketComment, utcnow
from app.db.session import Database
from app.retrieval.text import tokenize
from app.schemas import CommentOut, TicketCreate, TicketOut, TicketUpdate

# Words that describe any fault. Sharing only these does not make two incidents similar.
GENERIC_WORDS = frozenset(tokenize("keeps problem issue error working slow broken fails after"))

TEAM_BY_CATEGORY = {
    "network": "Network Operations",
    "security": "IT Security",
    "hardware": "Workplace IT",
    "software": "Business Applications",
}


def parse_ticket_key(key: str) -> int:
    match = re.fullmatch(rf"{TICKET_PREFIX}(\d{{1,9}})", key.strip().upper())
    if not match or int(match[1]) <= TICKET_OFFSET:
        raise InvalidInputError(f"{key!r} is not a valid ticket id. Expected a form like INC-1001.")
    return int(match[1]) - TICKET_OFFSET


def _to_out(ticket: Ticket) -> TicketOut:
    return TicketOut(
        id=ticket.key,
        title=ticket.title,
        description=ticket.description,
        category=ticket.category,
        priority=ticket.priority,
        status=ticket.status,
        requester=ticket.requester,
        assigned_team=ticket.assigned_team,
        resolution=ticket.resolution or "",
        created_at=ticket.created_at,
        updated_at=ticket.updated_at,
        comments=[
            CommentOut(author=c.author, body=c.body, created_at=c.created_at)
            for c in ticket.comments
        ],
    )


class TicketService:
    def __init__(self, db: Database) -> None:
        self._db = db

    def _load(self, session: Session, principal: Principal, key: str) -> Ticket:
        ticket = session.get(Ticket, parse_ticket_key(key))
        # The same error hides whether another person's ticket exists.
        hidden = ticket is None or ticket.deleted_at is not None
        if hidden or not (principal.is_staff or ticket.requester == principal.user_id):
            raise NotFoundError(f"Ticket {key.upper()} was not found")
        return ticket

    def create(self, principal: Principal, data: TicketCreate) -> TicketOut:
        with self._db.session() as session:
            ticket = Ticket(
                **data.model_dump(),
                status="open",
                resolution="",
                requester=principal.user_id,
                assigned_team=TEAM_BY_CATEGORY.get(data.category, "Service Desk"),
            )
            session.add(ticket)
            session.flush()
            return _to_out(ticket)

    def get(self, principal: Principal, key: str) -> TicketOut:
        with self._db.session() as session:
            return _to_out(self._load(session, principal, key))

    def search(
        self,
        principal: Principal,
        *,
        text: str | None = None,
        status: str | None = None,
        priority: str | None = None,
        mine_only: bool = False,
        limit: int = 20,
    ) -> list[TicketOut]:
        """Newest first. Any word of ``text`` may match the title or description."""
        query = select(Ticket).where(Ticket.deleted_at.is_(None))
        if mine_only or not principal.is_staff:
            query = query.where(Ticket.requester == principal.user_id)
        if status:
            query = query.where(Ticket.status == status)
        if priority:
            query = query.where(Ticket.priority == priority)
        words = re.findall(r"[a-z0-9]{3,}", (text or "").lower())
        if words:
            query = query.where(
                or_(
                    *(Ticket.title.icontains(w) for w in words),
                    *(Ticket.description.icontains(w) for w in words),
                )
            )
        with self._db.session() as session:
            rows = session.scalars(query.order_by(Ticket.created_at.desc()).limit(limit)).all()
            return [_to_out(t) for t in rows]

    def find_similar_resolved(self, text: str, limit: int = 2) -> list[dict]:
        """Past fixes across the company, without any requester details."""
        words = set(tokenize(text)) - GENERIC_WORDS
        with self._db.session() as session:
            rows = session.scalars(
                select(Ticket).where(
                    Ticket.deleted_at.is_(None),
                    Ticket.status.in_(["resolved", "closed"]),
                    Ticket.resolution != "",
                    Ticket.category != "security",
                )
            ).all()
            scored = [(len(words & set(tokenize(t.title))), t) for t in rows]
            best = sorted((s for s in scored if s[0]), key=lambda s: -s[0])[:limit]
            return [{"title": t.title, "resolution": t.resolution} for _, t in best]

    def update(self, principal: Principal, key: str, data: TicketUpdate) -> TicketOut:
        changes = data.model_dump(exclude_none=True)
        if not changes:
            raise InvalidInputError("Provide at least one field to update")
        if "resolution" in changes and not principal.is_staff:
            raise ForbiddenError("Only IT staff can write a resolution")
        with self._db.session() as session:
            ticket = self._load(session, principal, key)
            for field, value in changes.items():
                setattr(ticket, field, value)
            session.flush()
            return _to_out(ticket)

    def comment(self, principal: Principal, key: str, body: str) -> TicketOut:
        with self._db.session() as session:
            ticket = self._load(session, principal, key)
            ticket.comments.append(TicketComment(author=principal.user_id, body=body))
            ticket.updated_at = utcnow()
            session.flush()
            return _to_out(ticket)

    def delete(self, principal: Principal, key: str) -> None:
        """Soft delete, so that the record stays available for audit."""
        with self._db.session() as session:
            self._load(session, principal, key).deleted_at = utcnow()
