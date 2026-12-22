"""先在同一会话绑定量价上下文，再脱离数据库采集证据。"""

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import SHANGHAI, Settings
from app.domain.trading_windows import SwingWindow, swing_window
from app.errors import DependencyTimeout, InvalidInput
from app.infrastructure.files import FileStorage
from app.infrastructure.volume_price.archive import frozen_contexts
from app.infrastructure.volume_price.intraday_archive import read_archive, supplemental_inputs
from app.schemas.intraday import IntradayArchive, IntradayReport, IntradayRequest
from app.services.intraday_metrics import collect_metrics
from app.services.market import MarketService
from app.services.volume_price import VolumeRequest, WindowCollector
from app.services.volume_price_supplemental import collect_supplemental
from app.services.workflow import WorkflowService
from app.utils.database import release_read_transaction


async def select_context(
    workflow: WorkflowService, symbol: str, cutoff: datetime, version: str | None
) -> dict:
    if version:
        context = workflow.context_bundle(version)
        if context.get("context_version") != version:
            raise ValueError("冻结文件中的上下文版本与指定版本不一致")
        return context
    # 回看已过去的窗口，选目标截止前、日线已覆盖上一交易日的最近冻结版本。
    if datetime.now(SHANGHAI) >= cutoff + timedelta(minutes=1):
        candidates = []
        day = cutoff.date().isoformat()
        for identifier, item in frozen_contexts(workflow.storage_directory()):
            created = datetime.fromisoformat(item["generated_at"])
            if created > cutoff:
                continue
            sessions = (item.get("calendar") or {}).get("sessions", [])
            if day not in sessions or sessions.index(day) == 0:
                continue
            previous = sessions[sessions.index(day) - 1]
            materials = item.get("material_inventory", {}).get("materials", [])
            if any(
                m["symbol"] == symbol
                and m["state"] == "reusable"
                and m["raw"]["last_date"] == m["qfq"]["last_date"] == previous
                for m in materials
            ):
                candidates.append((created, identifier))
        if candidates:
            selected = max(candidates)[1]
            context = workflow.context_bundle(selected)
            if context.get("context_version") != selected:
                raise ValueError("目标时点冻结文件版本不匹配")
            return context
    return await workflow.prepare_context(symbols=[symbol])


@dataclass(frozen=True)
class PreparedCollection:
    request: VolumeRequest
    context: dict[str, Any]
    swing: SwingWindow | None

    async def collect(self, settings: Settings, *, replay: bool) -> tuple[dict, dict | None]:
        options = self.request
        receipt = await WindowCollector(settings, self.context, options).collect()
        report = None
        if options.for_metrics:
            report = await collect_metrics(
                settings,
                self.context,
                receipt,
                extended=options.extended,
                refresh=options.refresh,
                live=options.slot == "intraday"
                and options.cutoff is None
                and not options.supplemental,
                swing=self.swing,
            )
        if options.supplemental:
            evidence, path, ticks = supplemental_inputs(receipt, options.extended, options.slot)
            receipt["supplemental"] = await collect_supplemental(
                settings,
                evidence,
                path,
                evidence_sha256=receipt["evidence_sha256"],
                refresh=options.refresh,
                metric_ticks=ticks,
                live=options.cutoff is None,
            )
        if options.extended and replay:
            archive = await _read_day(settings, options.symbol, options.day)
            receipt["quote_replay"] = {
                "scope": "当日独立报价时点，不代替指标截止时点",
                "quotes": [q.model_dump(mode="json") for q in archive.quotes],
                "gaps": archive.gaps if archive.quotes else [*archive.gaps, "当日无可核实快照"],
            }
        return receipt, report


async def _read_day(settings: Settings, symbol: str, day: date) -> IntradayArchive:
    storage = FileStorage(settings.research.storage_path(), settings.research.storage)
    return await asyncio.to_thread(read_archive, storage, symbol, day)


async def prepare_collection(
    workflow: WorkflowService,
    request: VolumeRequest,
    *,
    session: AsyncSession,
    require_calendar: bool = False,
) -> PreparedCollection:
    """先选定冻结版本并释放自动读事务。网页用独立错误码报告日历及窗口缺口。"""
    context = await select_context(workflow, request.symbol, request.stamp, request.context_version)
    await release_read_transaction(session)
    if require_calendar and request.day.isoformat() not in (context.get("calendar") or {}).get(
        "sessions", []
    ):
        raise InvalidInput("INTRADAY_CALENDAR_GAP", "目标日不在冻结交易日历中")
    try:
        swing = swing_window(
            context["calendar"]["sessions"],
            request.symbol,
            request.stamp,
            list(request.times),
            request.swing_start,
            request.swing_confirmed_at,
        )
    except ValueError as exc:
        if require_calendar:
            raise InvalidInput("INVALID_INTRADAY_WINDOW", str(exc)) from exc
        raise
    return PreparedCollection(request, context, swing)


class IntradayService:
    def __init__(
        self,
        market: MarketService,
        workflow: WorkflowService,
        settings: Settings,
        session: AsyncSession,
    ) -> None:
        self.market = market
        self.workflow = workflow
        self.settings = settings
        self.session = session

    async def archive(self, symbol: str, day: date) -> IntradayArchive:
        await self.market.known_symbol(symbol)
        await release_read_transaction(self.session)
        try:
            return await _read_day(self.settings, symbol, day)
        except ValueError as exc:
            raise InvalidInput("INVALID_INTRADAY_ARCHIVE", "盘中归档标的或路径无效") from exc

    async def collect(self, symbol: str, payload: IntradayRequest) -> IntradayReport:
        await self.market.known_symbol(symbol)
        try:
            options = VolumeRequest(
                symbol=symbol,
                day=payload.trade_date,
                slot="intraday",
                cutoff=payload.cutoff,
                refresh=payload.refresh,
                swing_start=payload.swing_start,
                swing_confirmed_at=payload.swing_confirmed_at,
                intraday_metrics=True,
            )
        except ValueError as exc:
            raise InvalidInput("INVALID_INTRADAY_WINDOW", str(exc)) from exc
        try:
            prepared = await prepare_collection(
                self.workflow,
                options,
                session=self.session,
                require_calendar=True,
            )
            async with asyncio.timeout(150):
                receipt, report = await prepared.collect(self.settings, replay=False)
                if report is None:
                    raise ValueError("缺少盘中指标附件")
                # 即时报价缺口只影响这次响应，不能污染已冻结的指标及回放。
                result = IntradayReport.model_validate(report)
                if gap := receipt["metrics"]["quote_gap"]:
                    result.gaps.append(gap)
                    result.status = "partial"
                return result
        except TimeoutError as exc:
            raise DependencyTimeout(
                "INTRADAY_TIMEOUT", "盘中采集超时，已保留完成的缓存，请重试"
            ) from exc
        except (ValueError, KeyError, OSError) as exc:
            raise InvalidInput(
                "INTRADAY_EVIDENCE", "盘中证据校验失败，请核对资料或重新采集"
            ) from exc
