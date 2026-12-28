"""Simulated identity directory, software catalogue and service monitoring.

The state lives in the application database. To use real systems, replace this class
with one that calls your directory and monitoring APIs; the agent tools stay the same.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, ForbiddenError, InvalidInputError, NotFoundError
from app.core.security import Principal
from app.db.models import Employee, ServiceStatus, SoftwareItem
from app.db.session import Database


class ITOperationsService:
    def __init__(self, db: Database) -> None:
        self._db = db

    def _employee(self, session: Session, principal: Principal, username: str) -> Employee:
        name = username.strip().lower()
        if name in {"", "me", "self", "myself"}:
            name = principal.user_id
        if name != principal.user_id and not principal.is_staff:
            raise ForbiddenError("You can only manage your own account")
        employee = session.get(Employee, name)
        if employee is None:
            raise NotFoundError(f"No employee account named {name!r} exists")
        return employee

    @staticmethod
    def _software(session: Session, name: str) -> SoftwareItem:
        items = session.scalars(select(SoftwareItem)).all()
        wanted = name.strip().lower()
        for item in items:
            if wanted and (wanted == item.name.lower() or wanted in item.name.lower().split()):
                return item
        catalogue = ", ".join(sorted(i.name for i in items))
        raise InvalidInputError(
            f"{name!r} is not in the software catalogue. Available: {catalogue}"
        )

    # --- Read-only operations ---
    def get_account(self, principal: Principal, username: str) -> dict:
        with self._db.session() as session:
            e = self._employee(session, principal, username)
            return {
                "username": e.username,
                "full_name": e.full_name,
                "department": e.department,
                "status": e.status,
                "mfa_enrolled": e.mfa_enrolled,
                "must_reset_password": e.must_reset_password,
                "software": e.software,
            }

    def service_status(self, service: str = "all") -> list[dict]:
        wanted = service.strip().lower()
        with self._db.session() as session:
            rows = session.scalars(select(ServiceStatus).order_by(ServiceStatus.name)).all()
            if wanted not in {"", "all"}:
                known = ", ".join(r.name for r in rows)
                rows = [r for r in rows if wanted == r.name or wanted in r.aliases]
                if not rows:
                    raise NotFoundError(f"Unknown service {service!r}. Known services: {known}")
            return [
                {
                    "service": r.name,
                    "name": r.display_name,
                    "status": r.status,
                    "message": r.message,
                    "checks": r.checks,
                }
                for r in rows
            ]

    # --- Sensitive operations: a description for the approver, then the action ---
    def describe_password_reset(self, principal: Principal, username: str) -> str:
        with self._db.session() as session:
            e = self._employee(session, principal, username)
            return f"Force a password reset for {e.full_name} ({e.username})"

    def reset_password(self, principal: Principal, username: str) -> dict:
        with self._db.session() as session:
            e = self._employee(session, principal, username)
            e.must_reset_password = True
            return {
                "username": e.username,
                "result": "Password reset started. "
                "A reset link was sent to the registered recovery contact.",
            }

    def describe_unlock(self, principal: Principal, username: str) -> str:
        with self._db.session() as session:
            e = self._employee(session, principal, username)
            if e.status != "locked":
                raise ConflictError(f"The account {e.username} is not locked")
            return f"Unlock the account of {e.full_name} ({e.username})"

    def unlock_account(self, principal: Principal, username: str) -> dict:
        self.describe_unlock(principal, username)
        with self._db.session() as session:
            e = self._employee(session, principal, username)
            e.status = "active"
            return {"username": e.username, "result": "The account is unlocked."}

    def describe_software_grant(self, principal: Principal, username: str, software: str) -> str:
        with self._db.session() as session:
            e = self._employee(session, principal, username)
            item = self._software(session, software)
            if item.name in e.software:
                raise ConflictError(f"{e.username} already has access to {item.name}")
            return f"Grant {item.name} to {e.full_name} ({e.username})"

    def grant_software(self, principal: Principal, username: str, software: str) -> dict:
        self.describe_software_grant(principal, username, software)
        with self._db.session() as session:
            e = self._employee(session, principal, username)
            item = self._software(session, software)
            # Assign a new list: SQLAlchemy does not track in-place JSON changes.
            e.software = [*e.software, item.name]
            return {"username": e.username, "result": f"Access to {item.name} was granted."}
