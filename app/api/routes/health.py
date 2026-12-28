import logging

from fastapi import APIRouter, Response

from app import __version__
from app.api.deps import ContainerDep
from app.schemas import HealthResponse

router = APIRouter(tags=["Health"])
logger = logging.getLogger(__name__)


@router.get("/health", response_model=HealthResponse, summary="Liveness and readiness")
def health(container: ContainerDep, response: Response) -> HealthResponse:
    checks = {}
    for name, probe in (("database", container.db.ping), ("vector_store", container.store.count)):
        try:
            probe()
            checks[name] = "ok"
        except Exception:
            logger.exception("Health check failed", extra={"component": name})
            checks[name] = "unavailable"
    healthy = all(value == "ok" for value in checks.values())
    if not healthy:
        response.status_code = 503
    return HealthResponse(
        status="ok" if healthy else "degraded",
        version=__version__,
        llm_provider=container.settings.llm_provider,
        checks=checks,
    )
