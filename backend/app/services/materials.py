"""只读检查本地研究资料，区分可复用批次、补取缺口和等待条件。"""

import hashlib
import json
from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import Depends

from app.clock import database_time
from app.config import SHANGHAI
from app.dao.market import MarketDao
from app.domain.strategy import StrategyParameters
from app.errors import DomainError
from app.infrastructure.research_archive import ResearchArchive
from app.research_settings import DataSettings
from app.resources import ArchiveDep, MarketDaoDep, SettingsDep
from app.schemas import CalendarInput
from app.schemas.materials import MaterialInventory, MaterialStatus
from app.utils.database import begin_read_transaction, refresh_read_transaction

from .market import MarketService, MarketServiceDep
from .research_targets import ResearchTargetService, ResearchTargetServiceDep


class MaterialService:
    def __init__(
        self,
        dao: MarketDao,
        market: MarketService,
        targets: ResearchTargetService,
        archive: ResearchArchive,
        settings: DataSettings,
        parameters: StrategyParameters,
    ) -> None:
        self._dao = dao
        self._market = market
        self._targets = targets
        self._archive = archive
        self._settings = settings
        self._minimum_bars = parameters.minimum_bars

    @staticmethod
    def digest(payload: dict[str, Any]) -> str:
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    @staticmethod
    def series_summary(rows: list[dict[str, str]]) -> dict[str, Any]:
        sources = {row["source"] for row in rows}
        return {
            "rows": len(rows),
            "first_date": rows[0]["trade_date"] if rows else None,
            "last_date": rows[-1]["trade_date"] if rows else None,
            "source": next(iter(sources)) if len(sources) == 1 else None,
            "fetched_at": rows[-1]["fetched_at"] if rows else None,
        }

    async def inspect(
        self,
        target: dict[str, Any],
        calendar: CalendarInput | None,
        expected: str | None,
        calendar_warning: str | None,
        revision: dict[str, Any],
        now: datetime,
        minimum_bars: int,
    ) -> dict[str, Any]:
        symbol = target["symbol"]
        raw = await self._dao.bars(symbol, "raw")
        qfq = await self._dao.bars(symbol, "qfq")
        reasons = []
        fingerprint = revision.get("request_fingerprint")
        needs_fetch = not raw or not qfq
        if needs_fetch:
            reasons.append("缺少成对的未复权与前复权日线")
        if expected and raw and qfq:
            if raw[-1]["trade_date"] != expected or qfq[-1]["trade_date"] != expected:
                needs_fetch = True
                reasons.append(f"行情未覆盖最近应完成交易日 {expected}")
            if {r["trade_date"] for r in raw} != {r["trade_date"] for r in qfq}:
                needs_fetch = True
                reasons.append("未复权与前复权日期不一致，需整段重新取数")
            sources = {r["source"] for r in raw + qfq}
            batches = {r["fetched_at"] for r in raw + qfq}
            if len(sources) != 1 or len(batches) != 1:
                needs_fetch = True
                reasons.append("来源或采集批次混合，不能复用为同一资料批次")
            else:
                try:
                    timestamp = datetime.fromisoformat(next(iter(batches)))
                    if timestamp.tzinfo is None or timestamp > now + timedelta(seconds=5):
                        raise ValueError("invalid fetched_at")
                except ValueError:
                    needs_fetch = True
                    reasons.append("采集时间缺少时区或晚于本次检查时间")
            if calendar:
                known_dates = {day.isoformat() for day in calendar.sessions}
                if any(
                    row["trade_date"] > expected
                    or (
                        calendar.coverage_start.isoformat()
                        <= row["trade_date"]
                        <= calendar.coverage_end.isoformat()
                        and row["trade_date"] not in known_dates
                    )
                    for row in raw + qfq
                ):
                    needs_fetch = True
                    reasons.append("已存日线包含未来、未完成或非交易日数据")
                if qfq:
                    start = (
                        qfq[-minimum_bars]["trade_date"]
                        if minimum_bars and len(qfq) >= minimum_bars
                        else qfq[0]["trade_date"]
                    )
                    required = {day for day in known_dates if start <= day <= expected}
                    if required - {row["trade_date"] for row in qfq}:
                        if fingerprint != self._settings.daily_request_fingerprint():
                            needs_fetch = True
                            reasons.append("研究窗口内存在缺失交易日")
                        else:
                            reasons.append("已按当前范围取数，缺失交易日仍需核实停牌或来源")
        if fingerprint and fingerprint != self._settings.daily_request_fingerprint():
            needs_fetch = True
            reasons.append("历史取数范围或行情源配置已变化")
        latest = await self._dao.latest_sync_run(symbol, now)
        fetched = qfq[-1]["fetched_at"] if qfq else None
        if (
            latest
            and latest.status == "failed"
            and (not fetched or latest.created_at >= database_time(fetched))
        ):
            needs_fetch = True
            reasons.append("最近采集失败，需重新核实资料")
        if calendar_warning:
            reasons.append(calendar_warning)
        if len(qfq) < minimum_bars:
            reasons.append(f"不足{minimum_bars}个已收盘交易日，需核对来源范围或等待后续交易日")
            # 按完整范围请求后返回的短历史不反复取数，保留待核实或等待条件。
            if qfq and not fingerprint:
                needs_fetch = True
        calendar_ready = expected is not None
        if (
            calendar
            and minimum_bars
            and len(qfq) >= minimum_bars
            and qfq[-minimum_bars]["trade_date"] < calendar.coverage_start.isoformat()
        ):
            calendar_ready = False
            reasons.append(f"交易日历未覆盖用于判断的{minimum_bars}日样本")
        if not expected:
            needs_fetch = False
        ready = not reasons
        return {
            "symbol": symbol,
            "name": target["name"],
            "revision": revision.get("revision", 0),
            "can_reuse": not needs_fetch and expected is not None,
            "needs_fetch": needs_fetch,
            "analysis_ready": ready,
            "calendar_ready": calendar_ready,
            "state": "needs_calendar"
            if not expected
            else "needs_fetch"
            if needs_fetch
            else "reusable"
            if ready
            else "limited",
            "reasons": list(dict.fromkeys(reasons)),
            "raw": self.series_summary(raw),
            "qfq": self.series_summary(qfq),
        }

    async def inventory(
        self,
        now: datetime | None = None,
        *,
        targets: list[dict[str, Any]] | None = None,
        daily_rules: bool = True,
    ) -> dict[str, Any]:
        now = (now or datetime.now(SHANGHAI)).astimezone(SHANGHAI)
        await begin_read_transaction(self._dao.session)
        selected = targets is not None
        targets = targets if selected else await self._targets.list()
        minimum_bars = self._minimum_bars if daily_rules else 0
        calendar = await self._market.calendar()
        expected, warning = await self._market.expected_session(now)
        revisions = await self._dao.material_revisions([t["symbol"] for t in targets], now)
        scope_revision = {} if selected else await self._targets.scope_revision()
        evidence_revision = self.evidence_key(targets, calendar, revisions, scope_revision)
        assessment_revision = self.digest(
            {
                "evidence": evidence_revision,
                "day": now.date().isoformat(),
                "expected": expected,
                "minimum_bars": minimum_bars,
            }
        )
        cached = self._archive.material_cache(assessment_revision)
        if cached:
            checked = MaterialInventory.model_validate(cached).model_dump()
            if checked["evidence_revision"] != evidence_revision:
                raise DomainError("资料缓存修订不符，已停止复用")
            return {**checked, "checked_at": now.isoformat()}
        rows = [
            await self.cached_row(t, calendar, expected, warning, revisions, now, minimum_bars)
            for t in targets
        ]
        result = MaterialInventory(
            evidence_revision=evidence_revision,
            assessment_revision=assessment_revision,
            checked_at=now.isoformat(),
            expected_session=expected,
            calendar_source=calendar.source if calendar else None,
            calendar_warning=warning,
            status="ready" if rows and all(row["analysis_ready"] for row in rows) else "needs_data",
            materials=rows,
        ).model_dump()
        self._archive.save_material_cache(result)
        return result

    def evidence_key(
        self,
        targets: list[dict[str, Any]],
        calendar: CalendarInput | None,
        revisions: dict[str, Any],
        scope_revision: dict[str, int],
    ) -> str:
        return self.digest(
            {
                "policy": "materials-1",
                "targets": [(t["symbol"], t["name"], t["revision"]) for t in targets],
                "scope_revision": scope_revision,
                "calendar": calendar.model_dump(mode="json") if calendar else None,
                "data": revisions,
                "request": self._settings.daily_request_fingerprint(),
            }
        )

    async def evidence_revision(
        self, now: datetime, *, targets: list[dict[str, Any]] | None = None
    ) -> str:
        scope_revision = {} if targets is not None else await self._targets.scope_revision()
        if targets is None:
            targets = await self._targets.list()
        calendar = await self._market.calendar()
        revisions = await self._dao.material_revisions([t["symbol"] for t in targets], now)
        return self.evidence_key(targets, calendar, revisions, scope_revision)

    async def fresh_inventory(self) -> dict[str, Any]:
        await refresh_read_transaction(self._dao.session)
        return await self.inventory()

    async def cached_row(
        self,
        target: dict[str, Any],
        calendar: CalendarInput | None,
        expected: str | None,
        warning: str | None,
        revisions: dict[str, Any],
        now: datetime,
        minimum_bars: int | None = None,
    ) -> dict[str, Any]:
        minimum_bars = self._minimum_bars if minimum_bars is None else minimum_bars
        symbol = target["symbol"]
        version = revisions["datasets"].get(symbol, {})
        key = self.digest(
            {
                "scope": "material-row-2",
                "minimum_bars": minimum_bars,
                "target": (symbol, target["name"], target["revision"]),
                "calendar": calendar.model_dump(mode="json") if calendar else None,
                "version": version,
                "attempt": revisions["attempts"].get(symbol),
                "request": self._settings.daily_request_fingerprint(),
                "day": now.date().isoformat(),
                "expected": expected,
            }
        )
        cached = self._archive.material_cache(key)
        if cached:
            return MaterialStatus.model_validate(cached["row"]).model_dump()
        row = await self.inspect(target, calendar, expected, warning, version, now, minimum_bars)
        self._archive.save_material_cache({"assessment_revision": key, "row": row})
        return row

    async def for_symbol(self, symbol: str, now: datetime) -> dict[str, Any]:
        targets = await self._targets.list()
        target = next((row for row in targets if row["symbol"] == symbol), None)
        if target is None:
            raise DomainError("研究范围已变化，请重新检查观察列表")
        calendar = await self._market.calendar()
        expected, warning = await self._market.expected_session(now)
        revisions = await self._dao.material_revisions([symbol], now)
        return await self.cached_row(target, calendar, expected, warning, revisions, now)


def new_material_service(
    dao: MarketDaoDep,
    market: MarketServiceDep,
    targets: ResearchTargetServiceDep,
    archive: ArchiveDep,
    settings: SettingsDep,
) -> MaterialService:
    return MaterialService(
        dao,
        market,
        targets,
        archive,
        settings.research.data,
        settings.research.strategy.parameters(),
    )


MaterialServiceDep = Annotated[MaterialService, Depends(new_material_service)]
