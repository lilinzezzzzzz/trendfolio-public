"""按研究时段组织真实行情采集、重试和降级诊断。"""

import asyncio
import time as clock
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from app.config import SHANGHAI
from app.dao.market import MarketDao
from app.domain.market_time import snapshot_usable
from app.errors import CollectionError, DependencyUnavailable, DomainError
from app.infrastructure.research_archive import ResearchArchive
from app.providers.market import MarketDataProvider
from app.research_settings import ResearchSettings, Slot
from app.schemas.market import CalendarInput
from app.schemas.workflow import IntradayInput
from app.utils.database import refresh_read_transaction, release_read_transaction

from .market import MarketService
from .materials import MaterialService
from .research_supplement import ResearchSupplement
from .research_targets import ResearchTargetService


class WorkflowDataService:
    def __init__(
        self,
        dao: MarketDao,
        targets: ResearchTargetService,
        market: MarketService,
        provider: MarketDataProvider,
        calendar_provider: Callable[[int], CalendarInput],
        settings: ResearchSettings,
        materials: MaterialService,
        archive: ResearchArchive,
        supplement: ResearchSupplement,
        prepare_timeout: float,
    ) -> None:
        self._dao = dao
        self._targets = targets
        self._market = market
        self._provider = provider
        self._calendar_provider = calendar_provider
        self._settings = settings
        self._materials = materials
        self._archive = archive
        self.supplement = supplement
        self._prepare_timeout = prepare_timeout

    async def prepare_material(self, symbol: str) -> dict[str, Any]:
        try:
            # 网页按标的一次补取，CLI 批量任务仍使用配置中的完整重试策略。
            async with asyncio.timeout(self._prepare_timeout):
                collection = await self.sync(symbols=[symbol], single_attempt=True)
                inventory = await self._materials.fresh_inventory()
                return {"collection": collection, "inventory": inventory}
        except TimeoutError as exc:
            raise DependencyUnavailable(
                "COLLECTION_TIMEOUT", "本次补取超时；已有资料保留，请重新检查缺口后重试"
            ) from exc

    async def _daily(self, symbol: str, now: datetime, force: bool) -> dict[str, Any]:
        started = clock.monotonic()
        await release_read_transaction(self._dao.session)
        async with self._archive.data_lock("daily", symbol):
            now += timedelta(seconds=clock.monotonic() - started)
            # 取得跨进程锁后重新核对，另一个任务可能已补齐同一批资料。
            await refresh_read_transaction(self._dao.session)
            row = await self._materials.for_symbol(symbol, now)
            if not force and not row["needs_fetch"]:
                return {
                    "symbol": symbol,
                    "sessions": row["qfq"]["rows"],
                    "last_date": row["qfq"]["last_date"],
                    "source": row["qfq"]["source"],
                    "mode": "reuse_existing",
                    "reused": True,
                }
            result = await self._market.sync_symbol(symbol, now=now)
            return {**result, "reused": False}

    async def _snapshot(self, symbol: str, now: datetime, force: bool) -> dict[str, Any]:
        started = clock.monotonic()
        config = self._settings.data.intraday_request_fingerprint()
        async with self._archive.data_lock("intraday", symbol):
            now += timedelta(seconds=clock.monotonic() - started)
            cached = self._archive.intraday_cache(symbol, now.date().isoformat())
            if cached and not force and cached.get("config") == config:
                try:
                    parsed = IntradayInput.model_validate(cached["snapshot"])
                    if snapshot_usable(parsed, symbol, now):
                        return parsed.model_dump(mode="json")
                except KeyError, ValueError:
                    pass
            requested = clock.monotonic()
            snapshot = await self._provider.snapshot(symbol, now)
            parsed = IntradayInput.model_validate(snapshot)
            checked_at = now + timedelta(seconds=clock.monotonic() - requested)
            if not snapshot_usable(parsed, symbol, checked_at):
                raise DomainError("午间报价代码、日期或时间不合格，未写入复用缓存")
            self._archive.save_intraday_cache(
                symbol,
                now.date().isoformat(),
                {"config": config, "snapshot": parsed.model_dump(mode="json")},
            )
            return parsed.model_dump(mode="json")

    async def ensure_calendar(self, now: datetime) -> CalendarInput:
        calendar = await self._market.calendar()
        if not calendar or not calendar.coverage_start <= now.date() <= calendar.coverage_end:
            calendar = self._calendar_provider(now.year)
            await self._market.save_calendar(calendar)
        return calendar

    async def sync(
        self,
        slot: Slot | None = None,
        *,
        now: datetime | None = None,
        force: bool = False,
        symbols: list[str] | None = None,
        single_attempt: bool = False,
    ) -> dict[str, Any]:
        realtime = now is None
        now = now or datetime.now(SHANGHAI)
        started = clock.monotonic()
        settings = self._settings
        calendar = await self.ensure_calendar(now)
        targets = await self._targets.list()
        if symbols is not None:
            requested = set(symbols)
            targets = [target for target in targets if target["symbol"] in requested]
            if len(targets) != len(requested):
                raise DomainError("研究范围已变化，请重新检查观察列表")
        if not targets:
            raise DomainError("请先添加ETF研究标的")
        # 网络采集不持有前一步读取的 SQLite 事务。
        await release_read_transaction(self._dao.session)
        symbols = [target["symbol"] for target in targets]
        attempts = 1 if single_attempt else settings.data.daily.max_attempts
        results, errors, snapshots, diagnostics = [], [], {}, []
        for symbol in symbols:
            diagnostic = {
                "symbol": symbol,
                "attempts": [],
                "status": "failed",
                "cached_data_as_of": None,
            }
            for attempt in range(1, attempts + 1):
                try:
                    check_time = now + timedelta(seconds=clock.monotonic() - started)
                    result = await self._daily(symbol, check_time, force)
                    results.append(result)
                    if not result["reused"]:
                        diagnostic["attempts"].append({"attempt": attempt, "status": "success"})
                    diagnostic.update(
                        status="success",
                        data_as_of=result["last_date"],
                        source=result["source"],
                        reused=result["reused"],
                    )
                    break
                except DomainError as exc:
                    retryable = isinstance(exc, CollectionError) and exc.retryable
                    diagnostic["attempts"].append(
                        {
                            "attempt": attempt,
                            "status": "failed",
                            "error": str(exc),
                            "retryable": retryable,
                        }
                    )
                    if not retryable or attempt == attempts:
                        errors.append(f"{symbol}：{exc}")
                        cached = await self._market.bars_for(symbol, "raw")
                        diagnostic["cached_data_as_of"] = (
                            cached[-1]["trade_date"] if cached else None
                        )
                        await release_read_transaction(self._dao.session)
                        break
                    await asyncio.sleep(settings.data.daily.retry_backoff_seconds)
            diagnostics.append(diagnostic)
            check_time = now + timedelta(seconds=clock.monotonic() - started)
            if (
                slot == "midday"
                and check_time.date() in calendar.sessions
                and settings.slots.get(slot).contains(check_time.time())
            ):
                try:
                    await release_read_transaction(self._dao.session)
                    snapshots[symbol] = await self._snapshot(symbol, check_time, force)
                except (DomainError, ValueError, TimeoutError) as exc:
                    errors.append(f"{symbol}午间：{exc}")
                    diagnostic["intraday_error"] = str(exc)
        if slot is None and settings.data.sources.hithink.enabled:
            await release_read_transaction(self._dao.session)
            for diagnostic in diagnostics:
                # 补充来源独立于主源重试和就绪判断，网页请求保留响应时间。
                budget = self._prepare_timeout - (clock.monotonic() - started) - 1
                try:
                    async with asyncio.timeout(max(0, budget) if single_attempt else None):
                        failures = await self.supplement.refresh(
                            diagnostic["symbol"],
                            datetime.now(SHANGHAI) if realtime else now,
                            force=force,
                            calendar=calendar,
                        )
                except TimeoutError:
                    failures = {"timeout": "同花顺补取超时"}
                diagnostic["hithink_errors"] = failures
        return {
            "calendar_source": calendar.source,
            "coverage_end": str(calendar.coverage_end),
            "daily": results,
            "snapshots": snapshots,
            "errors": errors,
            "diagnostics": diagnostics,
            "config_fingerprint": settings.fingerprint(),
        }
