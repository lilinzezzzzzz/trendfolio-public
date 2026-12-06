"""研究标的列表接口，与持仓和实际账本独立。"""

from typing import Annotated

from fastapi import APIRouter, Path

from app.schemas.research_targets import (
    ResearchTargetInput,
    ResearchTargetOutput,
    ResearchTargetRemoval,
    ResearchTargetResult,
)
from app.services.research_targets import ResearchTargetServiceDep
from app.services.workflow import WorkflowServiceDep

router = APIRouter(tags=["research-targets"])
Symbol = Annotated[str, Path(pattern=r"^\d{6}$")]


@router.get("/research-targets", response_model=list[ResearchTargetOutput])
async def get_research_targets(targets: ResearchTargetServiceDep):
    return await targets.list()


@router.post("/research-targets", response_model=ResearchTargetResult)
async def add_research_target(
    payload: ResearchTargetInput,
    targets: ResearchTargetServiceDep,
    workflow: WorkflowServiceDep,
):
    target, created = await targets.add(payload)
    return {
        "created": created,
        "target": target,
        "context_warning": await workflow.refresh_after_write(),
    }


@router.delete("/research-targets/{symbol}", response_model=ResearchTargetRemoval)
async def remove_research_target(
    symbol: Symbol,
    targets: ResearchTargetServiceDep,
    workflow: WorkflowServiceDep,
):
    removed = await targets.remove(symbol)
    return {"removed": removed, "context_warning": await workflow.refresh_after_write()}
