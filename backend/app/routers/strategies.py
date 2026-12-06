"""研究策略目录、Markdown 与不可变修订。"""

from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse

from app.schemas.strategy import (
    ArchiveState,
    StrategyCreate,
    StrategyDetail,
    StrategyReset,
    StrategySummary,
    StrategyUpdate,
)
from app.services.strategy import StrategyServiceDep

router = APIRouter(tags=["strategies"])


@router.get("/strategies", response_model=list[StrategySummary])
async def list_strategies(service: StrategyServiceDep):
    return await service.list()


@router.post("/strategies", response_model=StrategyDetail, status_code=201)
async def create_strategy(payload: StrategyCreate, service: StrategyServiceDep):
    return await service.create(payload)


@router.get("/strategies/{strategy_id}", response_model=StrategyDetail)
async def strategy_detail(
    strategy_id: str, service: StrategyServiceDep, revision: int | None = Query(None, ge=1)
):
    return await service.detail(strategy_id, revision)


@router.put("/strategies/{strategy_id}", response_model=StrategyDetail)
async def update_strategy(strategy_id: str, payload: StrategyUpdate, service: StrategyServiceDep):
    return await service.change(strategy_id, payload.expected_generation, document=payload)


@router.put("/strategies/{strategy_id}/archive-state", response_model=StrategyDetail)
async def archive_strategy(strategy_id: str, payload: ArchiveState, service: StrategyServiceDep):
    return await service.change(strategy_id, payload.expected_generation, archived=payload.archived)


@router.post("/strategies/{strategy_id}/reset", response_model=StrategyDetail)
async def reset_strategy(strategy_id: str, payload: StrategyReset, service: StrategyServiceDep):
    return await service.change(strategy_id, payload.expected_generation, reset=True)


@router.get("/strategies/{strategy_id}/markdown", response_class=PlainTextResponse)
async def strategy_markdown(
    strategy_id: str, service: StrategyServiceDep, revision: int | None = Query(None, ge=1)
):
    item = await service.detail(strategy_id, revision)
    return PlainTextResponse(
        item.markdown,
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{item.id}-v{item.revision}.md"'},
    )
