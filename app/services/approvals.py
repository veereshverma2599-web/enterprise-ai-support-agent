"""Persistence and rules for human approval requests."""

from sqlalchemy import select, update

from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.security import Principal, Role
from app.db.models import ApprovalRequest, utcnow
from app.db.session import Database
from app.schemas import ApprovalOut


def _to_out(row: ApprovalRequest) -> ApprovalOut:
    return ApprovalOut.model_validate(row, from_attributes=True)


class ApprovalService:
    def __init__(self, db: Database, allow_self_approval: bool = False) -> None:
        self._db = db
        self._allow_self_approval = allow_self_approval

    def request(
        self,
        *,
        tool_call_id: str,
        thread_id: str,
        requested_by: str,
        tool_name: str,
        arguments: dict,
        summary: str,
    ) -> ApprovalOut:
        """Create a request, or return the existing one when a graph node is replayed."""
        with self._db.session() as session:
            row = session.scalar(
                select(ApprovalRequest).where(ApprovalRequest.tool_call_id == tool_call_id)
            )
            if row is None:
                row = ApprovalRequest(
                    tool_call_id=tool_call_id,
                    thread_id=thread_id,
                    requested_by=requested_by,
                    tool_name=tool_name,
                    arguments=arguments,
                    summary=summary,
                    status="pending",
                    decision_note="",
                )
                session.add(row)
                session.flush()
            return _to_out(row)

    def list(self, principal: Principal, status: str | None = None) -> list[ApprovalOut]:
        query = select(ApprovalRequest).order_by(ApprovalRequest.created_at.desc())
        if not principal.can_approve:
            query = query.where(ApprovalRequest.requested_by == principal.user_id)
        if status:
            query = query.where(ApprovalRequest.status == status)
        with self._db.session() as session:
            return [_to_out(r) for r in session.scalars(query.limit(200))]

    def get(self, approval_id: str) -> ApprovalOut:
        with self._db.session() as session:
            row = session.get(ApprovalRequest, approval_id)
            if row is None:
                raise NotFoundError("Approval request was not found")
            return _to_out(row)

    def claim(
        self, principal: Principal, approval_id: str, approved: bool, note: str
    ) -> ApprovalOut:
        """Record a decision exactly once, even when two approvers click together."""
        principal.require(Role.APPROVER, Role.ADMIN)
        current = self.get(approval_id)
        if current.requested_by == principal.user_id and not self._allow_self_approval:
            raise ForbiddenError("You cannot decide on your own request")
        with self._db.session() as session:
            result = session.execute(
                update(ApprovalRequest)
                .where(ApprovalRequest.id == approval_id, ApprovalRequest.status == "pending")
                .values(
                    status="approved" if approved else "rejected",
                    decided_by=principal.user_id,
                    decision_note=note,
                    decided_at=utcnow(),
                )
            )
            if result.rowcount != 1:
                raise ConflictError("This request has already been decided")
        return self.get(approval_id)

    def release(self, approval_id: str) -> None:
        """Return a claimed request to the queue when its workflow could not resume."""
        with self._db.session() as session:
            session.execute(
                update(ApprovalRequest)
                .where(
                    ApprovalRequest.id == approval_id,
                    ApprovalRequest.status.in_(["approved", "rejected"]),
                )
                .values(status="pending", decided_by=None, decision_note="", decided_at=None)
            )

    def finish(self, tool_call_id: str, succeeded: bool) -> None:
        with self._db.session() as session:
            session.execute(
                update(ApprovalRequest)
                .where(ApprovalRequest.tool_call_id == tool_call_id)
                .values(status="executed" if succeeded else "failed")
            )
