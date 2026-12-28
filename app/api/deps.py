"""Shared FastAPI dependencies."""

from typing import Annotated

from fastapi import Depends, Header, Request, Security
from fastapi.security import APIKeyHeader

from app.core.container import Container
from app.core.security import Principal, authenticate

_api_key = APIKeyHeader(
    name="X-API-Key", auto_error=False, description="Required when AUTH_ENABLED=true"
)


def get_container(request: Request) -> Container:
    return request.app.state.container


ContainerDep = Annotated[Container, Depends(get_container)]


def get_principal(
    container: ContainerDep,
    api_key: Annotated[str | None, Security(_api_key)] = None,
    x_user_id: Annotated[
        str | None, Header(description="Development only: act as this user", max_length=100)
    ] = None,
    x_user_role: Annotated[
        str | None,
        Header(description="Development only: employee, agent, approver or admin"),
    ] = None,
) -> Principal:
    return authenticate(container.settings, api_key, x_user_id, x_user_role)


PrincipalDep = Annotated[Principal, Depends(get_principal)]
