import asyncio
from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response
from pydantic import ValidationError

from app.config import SHANGHAI
from app.domain.forecast import METHOD_NAME, METHOD_VERSION
from app.errors import AppError
from app.infra.database import SessionDep
from app.infrastructure.files import FileStorage
from app.resources import SettingsDep
from app.schemas.agent_task import AgentTaskSnapshot
from app.schemas.intraday import IntradayArchive, IntradayReport, IntradayRequest
from app.schemas.target_research import (
    TargetResearchArchiveReceipt,
    TargetResearchEvidence,
    TargetResearchResult,
    TargetResearchSubmission,
)
from app.services.intraday_archive import read_archive
from app.services.intraday_metrics import collect_metrics
from app.services.market import MarketServiceDep
from app.services.swing import swing_window
from app.services.target_research import TargetResearchServiceDep
from app.services.trend import TrendServiceDep
from app.services.volume_price import collect_window, etf_secid, select_context, window_minutes
from app.services.workflow import WorkflowServiceDep
from app.utils.database import release_read_transaction

from ..imports import parse_market_csv
from ..schemas import CalendarInput, MarketImport
from ..schemas.forecast import TrendForecast
from ..schemas.research import ResearchSnapshot
from ..schemas.responses import BarHistory, CalendarStatus, MarketResult, SyncRunOutput

router = APIRouter(tags=["market"])
Symbol = Annotated[str, Path(pattern=r"^\d{6}$")]


@router.get("/market/{symbol}/bars", response_model=BarHistory)
async def get_bars(
    symbol: Symbol, market_service: MarketServiceDep, adjustment: Literal["raw", "qfq"] = "qfq"
):
    await market_service.known_symbol(symbol)
    return {
        "symbol": symbol,
        "adjustment": adjustment,
        "bars": await market_service.bars_for(symbol, adjustment),
    }


@router.get("/market/{symbol}/research", response_model=ResearchSnapshot)
async def market_research(
    symbol: Symbol,
    market_service: MarketServiceDep,
    trend_service: TrendServiceDep,
    settings: SettingsDep,
):
    await market_service.known_symbol(symbol)
    snapshot = await trend_service.research_snapshot(symbol)
    return {
        **snapshot,
        "forecast_method": {"name": METHOD_NAME, "version": METHOD_VERSION},
        "agent_target_research_enabled": settings.target_research_submission_enabled,
    }


@router.get("/market/{symbol}/intraday", response_model=IntradayArchive)
async def intraday_archive(
    symbol: Symbol,
    trade_date: date,
    market_service: MarketServiceDep,
    settings: SettingsDep,
    response: Response,
) -> IntradayArchive:
    await market_service.known_symbol(symbol)
    response.headers["Cache-Control"] = "no-store"
    storage = FileStorage(settings.research.storage_path(), settings.research.storage)
    try:
        return await asyncio.to_thread(read_archive, storage, symbol, trade_date)
    except ValueError as exc:
        raise AppError("INVALID_INTRADAY_ARCHIVE", "盘中归档标的或路径无效", 422) from exc


@router.post("/market/{symbol}/intraday/collect", response_model=IntradayReport)
async def collect_intraday(
    symbol: Symbol,
    payload: IntradayRequest,
    market_service: MarketServiceDep,
    workflow: WorkflowServiceDep,
    session: SessionDep,
    settings: SettingsDep,
) -> IntradayReport:
    await market_service.known_symbol(symbol)
    now = datetime.now(SHANGHAI)
    try:
        etf_secid(symbol)
        stamp, times = window_minutes(payload.trade_date, "intraday", payload.cutoff, now, symbol)
    except ValueError as exc:
        raise AppError("INVALID_INTRADAY_WINDOW", str(exc), 422) from exc
    try:
        context = await select_context(workflow, symbol, stamp, None)
        await release_read_transaction(session)
        sessions = (context.get("calendar") or {}).get("sessions", [])
        if payload.trade_date.isoformat() not in sessions:
            raise AppError("INTRADAY_CALENDAR_GAP", "目标日不在冻结交易日历中", 422)
        try:
            swing = swing_window(
                sessions,
                symbol,
                stamp,
                times,
                payload.swing_start,
                payload.swing_confirmed_at,
            )
        except ValueError as exc:
            raise AppError("INVALID_INTRADAY_WINDOW", str(exc), 422) from exc
        async with asyncio.timeout(150):
            receipt = await collect_window(
                settings,
                context,
                symbol,
                payload.trade_date,
                "intraday",
                payload.cutoff,
                payload.refresh,
                now=now,
                for_metrics=True,
            )
            report = await collect_metrics(
                settings,
                context,
                receipt,
                extended=True,
                refresh=payload.refresh,
                live=payload.cutoff is None,
                swing=swing,
            )
            if receipt["metrics"]["quote_gap"]:
                report["gaps"].append(receipt["metrics"]["quote_gap"])
                report["status"] = "partial"
            return IntradayReport.model_validate(report)
    except TimeoutError as exc:
        raise AppError("INTRADAY_TIMEOUT", "盘中采集超时，已保留完成的缓存，请重试", 504) from exc
    except (ValueError, KeyError, OSError) as exc:
        raise AppError("INTRADAY_EVIDENCE", "盘中证据校验失败，请核对资料或重新采集", 422) from exc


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
    market_service: MarketServiceDep,
    trend_service: TrendServiceDep,
    response: Response,
    request: Request,
    expected_revision: Annotated[str, Query(pattern=r"^[a-f0-9]{64}$")],
):
    response.headers["Cache-Control"] = "no-store"
    await market_service.known_symbol(symbol)
    result = await trend_service.forecast(symbol, expected_revision)
    current_strategy = request.app.state.settings.research.strategy.parameters()
    if result.strategy_profile_hash != current_strategy.fingerprint:
        raise AppError("FORECAST_STALE", "预测期间策略参数发生变化，请刷新后重新预测", 409)
    return result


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
        payload = parse_market_csv(body.decode("utf-8-sig"), source)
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
