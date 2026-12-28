"""Caller identity and role checks."""

import hmac
from dataclasses import dataclass
from enum import StrEnum

from app.core.config import Settings
from app.core.exceptions import ForbiddenError, InvalidInputError, UnauthorizedError


class Role(StrEnum):
    EMPLOYEE = "employee"
    AGENT = "agent"
    APPROVER = "approver"
    ADMIN = "admin"


STAFF_ROLES = frozenset({Role.AGENT, Role.APPROVER, Role.ADMIN})
APPROVER_ROLES = frozenset({Role.APPROVER, Role.ADMIN})


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: Role

    @property
    def is_staff(self) -> bool:
        return self.role in STAFF_ROLES

    @property
    def can_approve(self) -> bool:
        return self.role in APPROVER_ROLES

    @property
    def document_access(self) -> list[str]:
        """Document access labels this caller may read."""
        return ["all", "staff"] if self.is_staff else ["all"]

    def require(self, *roles: Role) -> None:
        if self.role not in roles:
            allowed = ", ".join(sorted(roles))
            raise ForbiddenError(f"This operation requires one of these roles: {allowed}")


def parse_role(value: str) -> Role:
    try:
        return Role(value.strip().lower())
    except ValueError as exc:
        raise InvalidInputError(f"Unknown role: {value!r}") from exc


def parse_api_keys(raw: str) -> dict[str, Principal]:
    """Parse 'key:user:role,key:user:role' into a lookup table."""
    keys: dict[str, Principal] = {}
    for position, entry in enumerate(filter(None, (e.strip() for e in raw.split(","))), start=1):
        parts = entry.split(":")
        if len(parts) != 3 or not all(p.strip() for p in parts):
            # Report the position only, so that a key never reaches the logs.
            raise ValueError(f"API_KEYS entry {position} must look like key:username:role")
        key, user, role = (p.strip() for p in parts)
        keys[key] = Principal(user, parse_role(role))
    return keys


def authenticate(
    settings: Settings,
    api_key: str | None,
    dev_user: str | None = None,
    dev_role: str | None = None,
) -> Principal:
    """Resolve the caller. X-User-* headers are honoured only while auth is disabled."""
    if not settings.auth_enabled:
        return Principal(dev_user or settings.dev_user, parse_role(dev_role or Role.EMPLOYEE))
    if not api_key:
        raise UnauthorizedError("Missing X-API-Key header")
    match = None
    for known, principal in parse_api_keys(settings.api_keys.get_secret_value()).items():
        if hmac.compare_digest(known.encode(), api_key.encode()):
            match = principal
    if match is None:
        raise UnauthorizedError("Invalid API key")
    return match
