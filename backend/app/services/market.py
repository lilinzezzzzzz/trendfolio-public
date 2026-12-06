"""行情导入与完整性校验；采集协议由 provider 负责。"""

from datetime import datetime, time, timedelta
from typing import Annotated, Any

from fastapi import Depends

from app.clock import now_iso
from app.config import SHANGHAI
from app.dao.market import MarketDao
from app.errors import CollectionError, DomainError
from app.providers.market import MarketDataProvider
from app.research_settings import DataSettings
from app.resources import MarketDaoDep, MarketProviderDep, SettingsDep
from app.schemas import CalendarInput, MarketImport
from app.utils.database import release_read_transaction, write_transaction

from .research_targets import ResearchTargetService, ResearchTargetServiceDep


class MarketService:
    def __init__(
        self,
        dao: MarketDao,
        targets: ResearchTargetService,
        provider: MarketDataProvider,
        settings: DataSettings,
    ) -> None:
        self._dao = dao
        self._targets = targets
        self._provider = provider
        self._settings = settings

    async def known_symbol(self, symbol: str) -> None:
        if not await self._targets.contains(symbol):
            raise DomainError("请先将该ETF添加到研究观察列表，无需建立持仓")

    async def research_scope_revision(self) -> dict[str, int]:
        return await self._targets.scope_revision()

    async def replace_bars(
        self,
        symbol: str,
        data: MarketImport,
        now: datetime | None = None,
        *,
        request_fingerprint: str | None = None,
    ) -> dict[str, Any]:
        async with write_transaction(self._dao.session):
            (await self.known_symbol(symbol))
            now = now or datetime.now(SHANGHAI)
            keys = {(b.trade_date, b.adjustment) for b in data.bars}
            if len(keys) != len(data.bars):
                raise DomainError("同一日期与复权口径存在重复记录")
            raw_dates = {b.trade_date for b in data.bars if b.adjustment == "raw"}
            adjusted_dates = {b.trade_date for b in data.bars if b.adjustment == "qfq"}
            if not raw_dates or raw_dates != adjusted_dates:
                raise DomainError("必须同时提供日期完全匹配的 raw 未复权和 qfq 前复权序列")
            if any(b.trade_date > now.date() for b in data.bars):
                raise DomainError("不接受未来行情")
            if now.time().replace(tzinfo=None) < time(15, 15) and now.date() in raw_dates:
                raise DomainError("15:15之前不接收当日K线，避免把未收盘数据当最终日线")
            # 整段替换，避免混用不同时点的前复权历史。
            await self._dao.replace_bars(symbol, data, now_iso(), request_fingerprint)
            return {
                "symbol": symbol,
                "sessions": len(raw_dates),
                "last_date": max(raw_dates).isoformat(),
                "source": data.source,
                "mode": "replace_entire_series",
            }

    async def bars_for(self, symbol: str, adjustment: str = "qfq") -> list[dict[str, str]]:
        return await self._dao.bars(symbol, adjustment)

    async def save_calendar(self, payload: CalendarInput) -> dict[str, Any]:
        async with write_transaction(self._dao.session):
            await self._dao.save_calendar(payload, now_iso())
        return payload.model_dump(mode="json")

    async def expected_session(self, now: datetime | None = None) -> tuple[str | None, str | None]:
        """缺少明确覆盖今天的交易日历时拒绝推断交易日，不将工作日直接视为交易日。"""
        now = now or datetime.now(SHANGHAI)
        payload = await self._dao.calendar()
        if not payload:
            return None, "交易日历未导入，不能确认是否为最近已收盘交易日"
        if not (payload.coverage_start <= now.date() <= payload.coverage_end):
            return None, "交易日历没有覆盖今天，需更新日历"
        cutoff = (
            now.date()
            if now.time().replace(tzinfo=None) >= time(15, 15)
            else now.date() - timedelta(days=1)
        )
        candidates = [d for d in payload.sessions if d <= cutoff]
        if not candidates:
            return None, "日历没有足够的历史交易日"
        return max(candidates).isoformat(), None

    async def sync_symbol(self, symbol: str, *, now: datetime | None = None) -> dict[str, Any]:
        await self.known_symbol(symbol)
        now = now or datetime.now(SHANGHAI)
        await release_read_transaction(self._dao.session)  # 网络等待不持有读取事务。
        try:
            data = await self._provider.daily(symbol, now)
            result = await self.replace_bars(
                symbol,
                data,
                now=now,
                request_fingerprint=self._settings.daily_request_fingerprint(),
            )
            async with write_transaction(self._dao.session):
                await self._dao.insert_sync_run(symbol, "success", result, now_iso())
            return result
        except TimeoutError:
            reason = (
                f"采集超时（日线总预算{self._settings.daily.timeout_seconds}秒）；"
                "原有行情保留，未用模拟数据代替"
            )
            retryable = True
        except Exception as exc:
            reason = str(exc)[:1500]
            retryable = isinstance(exc, CollectionError) and exc.retryable
        async with write_transaction(self._dao.session):
            await self._dao.insert_sync_run(symbol, "failed", reason, now_iso())
        raise CollectionError(reason, retryable=retryable)

    async def calendar(self) -> CalendarInput | None:
        return await self._dao.calendar()

    async def calendar_status(self) -> dict[str, Any]:
        payload = await self.calendar()
        expected, warning = await self.expected_session()
        return {
            "calendar": payload.model_dump(mode="json") if payload else None,
            "expected_session": expected,
            "warning": warning,
        }

    async def sync_runs(self, *, symbol: str | None = None) -> list[dict[str, Any]]:
        return await self._dao.sync_runs(symbol=symbol)


def new_market_service(
    dao: MarketDaoDep,
    targets: ResearchTargetServiceDep,
    provider: MarketProviderDep,
    settings: SettingsDep,
) -> MarketService:
    return MarketService(
        dao=dao,
        targets=targets,
        provider=provider,
        settings=settings.research.data,
    )


MarketServiceDep = Annotated[MarketService, Depends(new_market_service)]
