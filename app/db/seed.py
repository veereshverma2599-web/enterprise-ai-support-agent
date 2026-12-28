"""Load the synthetic company data set into an empty database."""

import json
import logging
from datetime import timedelta
from pathlib import Path

from sqlalchemy import func, select

from app.db.models import (
    Employee,
    ServiceStatus,
    SoftwareItem,
    Ticket,
    TicketComment,
    utcnow,
)
from app.db.session import Database

logger = logging.getLogger(__name__)


def _load(path: Path) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def seed_database(db: Database, seed_dir: Path) -> dict[str, int]:
    """Insert seed rows. Tables that already contain data are left untouched."""
    inserted: dict[str, int] = {}
    with db.session() as session:
        for model, filename in (
            (Employee, "employees.json"),
            (SoftwareItem, "software_catalog.json"),
            (ServiceStatus, "services.json"),
        ):
            if session.scalar(select(func.count()).select_from(model)):
                continue
            rows = _load(seed_dir / filename)
            session.add_all(model(**row) for row in rows)
            inserted[model.__tablename__] = len(rows)

        if not session.scalar(select(func.count()).select_from(Ticket)):
            rows = _load(seed_dir / "tickets.json")
            for row in rows:
                created = utcnow() - timedelta(days=row.pop("age_days"))
                comments = row.pop("comments", [])
                ticket = Ticket(**row, created_at=created, updated_at=created)
                ticket.comments = [TicketComment(**c, created_at=created) for c in comments]
                session.add(ticket)
                session.flush()  # Keeps ticket numbers in file order.
            inserted["tickets"] = len(rows)
    logger.info("Database seeded", extra={"inserted": inserted})
    return inserted
