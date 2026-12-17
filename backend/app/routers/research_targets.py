"""研究标的列表接口，与持仓和实际账本独立。"""

from typing import Annotated

from fastapi import APIRouter, Path

from app.dependencies import ResearchTargetServiceDep, WorkflowServiceDep
from app.schemas.research_targets import (
    ResearchTargetInput,
    ResearchTargetOutput,
    ResearchTargetRemoval,
    ResearchTargetResult,
)

router = APIRouter(tags=["research-targets"])
Symbol = Annotated[str, Path(pattern=r"^\d{6}$")]


@router.get("/research-targets", response_model=list[ResearchTargetOutput])
async def get_research_targets(targets: ResearchTargetServiceDep):
    return await targets.list()


@router.post("/research-targets", response_model=ResearchTargetResult)
async def add_research_target(
    payload: ResearchTargetInput,
    workflow: WorkflowServiceDep,
):
    return await workflow.add_target(payload)


@router.delete("/research-targets/{symbol}", response_model=ResearchTargetRemoval)
async def remove_research_target(
    symbol: Symbol,
    workflow: WorkflowServiceDep,
):
    return await workflow.remove_target(symbol)
