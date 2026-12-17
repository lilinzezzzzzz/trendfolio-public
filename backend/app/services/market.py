"""行情导入与完整性校验；采集协议由 provider 负责。"""

from datetime import datetime
from typing import Any

from app.clock import now_iso
from app.config import SHANGHAI
from app.dao.market import MarketDao
from app.domain.market_time import expected_session, validated_sessions
from app.errors import CollectionError, DomainError
from app.providers.market import MarketDataProvider
from app.research_settings import DataSettings
from app.schemas.market import CalendarInput, MarketImport
from app.utils.database import release_read_transaction, write_transaction

from .research_targets import ResearchTargetService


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
            await self.known_symbol(symbol)
            now = now or datetime.now(SHANGHAI)
            raw_dates = validated_sessions(data, now)
            # 整段替换，避免混用不同时点的前复权历史。
            await self._dao.replace_bars(symbol, data, now_iso(), request_fingerprint)
            result = {
                "symbol": symbol,
                "sessions": len(raw_dates),
                "last_date": max(raw_dates).isoformat(),
                "source": data.source,
                "mode": "replace_entire_series",
            }
            # 自动采集的行情、版本号与成功记录必须同时可见，手工导入不生成采集记录。
            if request_fingerprint is not None:
                await self._dao.insert_sync_run(symbol, "success", result, now_iso())
            return result

    async def bar_history(self, symbol: str, adjustment: str) -> dict[str, Any]:
        await self.known_symbol(symbol)
        return {
            "symbol": symbol,
            "adjustment": adjustment,
            "bars": await self.bars_for(symbol, adjustment),
        }

    async def bars_for(self, symbol: str, adjustment: str = "qfq") -> list[dict[str, str]]:
        return await self._dao.bars(symbol, adjustment)

    async def save_calendar(self, payload: CalendarInput) -> dict[str, Any]:
        async with write_transaction(self._dao.session):
            await self._dao.save_calendar(payload)
        return payload.model_dump(mode="json")

    async def expected_session(self, now: datetime | None = None) -> tuple[str | None, str | None]:
        """缺少明确覆盖今天的交易日历时拒绝推断交易日，不将工作日直接视为交易日。"""
        now = now or datetime.now(SHANGHAI)
        payload = await self._dao.calendar()
        return expected_session(payload, now)

    async def sync_symbol(self, symbol: str, *, now: datetime | None = None) -> dict[str, Any]:
        await self.known_symbol(symbol)
        now = now or datetime.now(SHANGHAI)
        await release_read_transaction(self._dao.session)  # 网络等待不持有读取事务。
        try:
            data = await self._provider.daily(symbol, now)
            return await self.replace_bars(
                symbol,
                data,
                now=now,
                request_fingerprint=self._settings.daily_request_fingerprint(),
            )
        except TimeoutError:
            reason = (
                f"采集超时（日线总预算{self._settings.daily.timeout_seconds}秒）；"
                "原有行情保留，未用模拟数据代替"
            )
            retryable = True
        except DomainError as exc:
            reason = str(exc)[:1500]
            retryable = isinstance(exc, CollectionError) and exc.retryable
        except Exception as exc:
            # 只记录异常类别，底层 SQL、连接信息和上游原文不进入回执。
            reason = f"行情采集或保存失败（{type(exc).__name__}）"
            retryable = False
        async with write_transaction(self._dao.session):
            await self._dao.insert_sync_run(symbol, "failed", reason, now_iso())
        raise CollectionError(reason, retryable=retryable)

    async def calendar(self) -> CalendarInput | None:
        return await self._dao.calendar()

    async def calendar_status(self) -> dict[str, Any]:
        payload = await self.calendar()
        expected, warning = expected_session(payload, datetime.now(SHANGHAI))
        return {
            "calendar": payload.model_dump(mode="json") if payload else None,
            "expected_session": expected,
            "warning": warning,
        }

    async def sync_runs(self, *, symbol: str | None = None) -> list[dict[str, Any]]:
        return await self._dao.sync_runs(symbol=symbol)
