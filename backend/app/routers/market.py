from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response
from pydantic import ValidationError

from app.dependencies import (
    IntradayServiceDep,
    MarketServiceDep,
    TargetResearchServiceDep,
    TrendServiceDep,
)
from app.domain.forecast import METHOD_NAME, METHOD_VERSION
from app.resources import CurrentStrategyDep, SettingsDep
from app.schemas.agent_task import AgentTaskSnapshot
from app.schemas.intraday import IntradayArchive, IntradayReport, IntradayRequest
from app.schemas.target_research import (
    TargetResearchArchiveReceipt,
    TargetResearchEvidence,
    TargetResearchResult,
    TargetResearchSubmission,
)

from ..schemas.forecast import TrendForecast
from ..schemas.market import (
    BarHistory,
    CalendarInput,
    CalendarStatus,
    MarketImport,
    MarketResult,
    SyncRunOutput,
)
from ..schemas.research import ResearchSnapshot

router = APIRouter(tags=["market"])
Symbol = Annotated[str, Path(pattern=r"^\d{6}$")]


@router.get("/market/{symbol}/bars", response_model=BarHistory)
async def get_bars(
    symbol: Symbol, market_service: MarketServiceDep, adjustment: Literal["raw", "qfq"] = "qfq"
):
    return await market_service.bar_history(symbol, adjustment)


@router.get("/market/{symbol}/research", response_model=ResearchSnapshot)
async def market_research(
    symbol: Symbol,
    trend_service: TrendServiceDep,
    settings: SettingsDep,
):
    snapshot = await trend_service.target_snapshot(symbol)
    return {
        **snapshot,
        "forecast_method": {"name": METHOD_NAME, "version": METHOD_VERSION},
        "agent_target_research_enabled": settings.target_research_submission_enabled,
    }


@router.get("/market/{symbol}/intraday", response_model=IntradayArchive)
async def intraday_archive(
    symbol: Symbol,
    trade_date: date,
    service: IntradayServiceDep,
    response: Response,
) -> IntradayArchive:
    response.headers["Cache-Control"] = "no-store"
    return await service.archive(symbol, trade_date)


@router.post("/market/{symbol}/intraday/collect", response_model=IntradayReport)
async def collect_intraday(
    symbol: Symbol,
    payload: IntradayRequest,
    service: IntradayServiceDep,
) -> IntradayReport:
    return await service.collect(symbol, payload)


@router.post("/market/{symbol}/agent-research/prepare", response_model=TargetResearchEvidence)
async def prepare_agent_research(
    symbol: Symbol, research: TargetResearchServiceDep
) -> TargetResearchEvidence:
    return await research.prepare(symbol)


@router.post(
    "/market/{symbol}/agent-research/tasks",
    response_model=AgentTaskSnapshot,
    status_code=202,
    responses={200: {"model": AgentTaskSnapshot, "description": "读取同一提交的原任务。"}},
)
async def submit_agent_research(
    symbol: Symbol,
    payload: TargetResearchSubmission,
    research: TargetResearchServiceDep,
    response: Response,
) -> AgentTaskSnapshot:
    task, created = await research.submit(symbol, payload)
    if not created:
        response.status_code = 200
    return task


@router.get(
    "/market/{symbol}/agent-research/tasks/{task_id}/result",
    response_model=TargetResearchResult,
)
async def get_agent_research_result(
    symbol: Symbol, task_id: UUID, research: TargetResearchServiceDep
) -> TargetResearchResult:
    return await research.result(symbol, task_id)


@router.post(
    "/market/{symbol}/agent-research/tasks/{task_id}/archive",
    response_model=TargetResearchArchiveReceipt,
)
async def archive_agent_research(
    symbol: Symbol,
    task_id: UUID,
    research: TargetResearchServiceDep,
    repair_export: bool = False,
) -> TargetResearchArchiveReceipt:
    return await research.archive(symbol, task_id, repair_export=repair_export)


@router.post("/market/{symbol}/import", response_model=MarketResult)
async def import_market(symbol: Symbol, payload: MarketImport, market_service: MarketServiceDep):
    return await market_service.replace_bars(symbol, payload)


@router.get("/market/{symbol}/forecast", response_model=TrendForecast)
async def market_forecast(
    symbol: Symbol,
    trend_service: TrendServiceDep,
    response: Response,
    current_strategy: CurrentStrategyDep,
    expected_revision: Annotated[str, Query(pattern=r"^[a-f0-9]{64}$")],
):
    response.headers["Cache-Control"] = "no-store"
    return await trend_service.current_forecast(
        symbol,
        expected_revision,
        current_strategy,
    )


@router.post("/market/{symbol}/import-csv", response_model=MarketResult)
async def import_csv(
    symbol: Symbol,
    request: Request,
    market_service: MarketServiceDep,
    source: str = Query(min_length=3, max_length=160),
):
    body = await request.body()
    if len(body) > 4_000_000:
        raise HTTPException(413, "CSV不能超过4MB")
    try:
        payload = MarketImport.from_csv(body.decode("utf-8-sig"), source)
    except (UnicodeDecodeError, ValidationError) as exc:
        raise HTTPException(422, "CSV校验失败，请检查字段、数值与日期格式") from exc
    return await market_service.replace_bars(symbol, payload)


@router.post("/market/{symbol}/sync", response_model=MarketResult)
async def sync(symbol: Symbol, market_service: MarketServiceDep):
    return await market_service.sync_symbol(symbol)


@router.get("/sync-runs", response_model=list[SyncRunOutput])
async def sync_runs(
    market_service: MarketServiceDep,
    symbol: Annotated[str | None, Query(pattern=r"^\d{6}$")] = None,
):
    return await market_service.sync_runs(symbol=symbol)


@router.get("/calendar", response_model=CalendarStatus)
async def get_calendar(market_service: MarketServiceDep):
    return await market_service.calendar_status()


@router.put("/calendar", response_model=CalendarInput)
async def put_calendar(payload: CalendarInput, market_service: MarketServiceDep):
    return await market_service.save_calendar(payload)
