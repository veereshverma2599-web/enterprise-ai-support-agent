from fastapi import APIRouter

from app.api.deps import ContainerDep, PrincipalDep
from app.core.security import Role
from app.schemas import EvaluationResponse

router = APIRouter(tags=["Evaluation"])


@router.post("/evaluation/run", response_model=EvaluationResponse, summary="Run the golden set")
def run_evaluation(container: ContainerDep, principal: PrincipalDep) -> EvaluationResponse:
    """Admin only. With LLM_PROVIDER=bedrock, each run makes billable model calls."""
    principal.require(Role.ADMIN)
    return container.evaluator.run()
