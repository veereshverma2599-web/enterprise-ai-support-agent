"""FastAPI application factory."""

import logging
import re
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from app import __version__
from app.api.routes import chat, evaluation, health, knowledge, tickets
from app.core.config import PROJECT_ROOT, Settings, get_settings
from app.core.container import Container
from app.core.exceptions import AppError
from app.core.logging import configure_logging, request_id_var

logger = logging.getLogger(__name__)
API_PREFIX = "/api/v1"


def _error(status: int, code: str, message: str, details: list | None = None) -> JSONResponse:
    body = {"code": code, "message": message, "request_id": request_id_var.get()}
    if details is not None:
        body["details"] = details
    return JSONResponse({"error": body}, status_code=status)


def _register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return _error(exc.status_code, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        # The rejected input is left out, because it may hold private data.
        details = [
            {"field": ".".join(map(str, e["loc"])), "message": e["msg"]} for e in exc.errors()
        ]
        return _error(422, "invalid_input", "The request is not valid", details)


def _register_request_logging(app: FastAPI) -> None:
    @app.middleware("http")
    async def log_requests(request: Request, call_next: Callable):
        supplied = request.headers.get("X-Request-ID", "")
        valid = re.fullmatch(r"[A-Za-z0-9._-]{1,64}", supplied)
        request_id = supplied if valid else uuid4().hex[:16]
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        try:
            try:
                response = await call_next(request)
            except Exception:
                logger.exception("Unhandled error")
                response = _error(500, "internal_error", "An unexpected error occurred")
            response.headers["X-Request-ID"] = request_id
            logger.info(
                "Request handled",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
            return response
        finally:
            request_id_var.reset(token)


def create_app(settings: Settings | None = None, container: Container | None = None) -> FastAPI:
    settings = settings or (container.settings if container else get_settings())
    configure_logging(settings.log_level, settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # A container that is passed in belongs to the caller, who also closes it.
        active = container or await run_in_threadpool(Container, settings)
        app.state.container = active
        try:
            if settings.bootstrap_on_startup:
                await run_in_threadpool(active.bootstrap)
            yield
        finally:
            if container is None:
                active.close()

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="Multi-agent employee support with hybrid RAG, tools and human approval.",
        lifespan=lifespan,
    )
    _register_error_handlers(app)
    _register_request_logging(app)
    for module in (health, chat, knowledge, tickets, evaluation):
        app.include_router(module.router, prefix=API_PREFIX)

    @app.get("/", include_in_schema=False)
    async def demo_page() -> FileResponse:
        return FileResponse(PROJECT_ROOT / "app" / "static" / "index.html")

    return app
