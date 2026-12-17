"""按同一次读取生成图表、数据质量和趋势研究快照。"""

from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Any

from app.config import SHANGHAI
from app.dao.market import MarketDao
from app.domain.forecast import FIT_WINDOW, METHOD_VERSION, calculate_forecasts
from app.domain.market_time import closed_bars, expected_session
from app.domain.materials import DailySeries
from app.domain.strategy import StrategyParameters
from app.domain.trend_snapshot import build_snapshot
from app.errors import StateConflict
from app.schemas.forecast import TrendForecast
from app.schemas.market import CalendarInput
from app.utils.database import begin_read_transaction, refresh_read_transaction

from .market import MarketService


class TrendService:
    def __init__(
        self,
        dao: MarketDao,
        market: MarketService,
        parameters: StrategyParameters,
    ) -> None:
        self._dao = dao
        self._market = market
        self._parameters = parameters

    async def research_snapshot(
        self,
        symbol: str,
        now: datetime | None = None,
        *,
        verified_target_revision: int | None = None,
    ) -> dict[str, Any]:
        """图表、指标和采集状态来自同一读取快照。"""
        now = (now or datetime.now(SHANGHAI)).astimezone(SHANGHAI)
        await begin_read_transaction(self._dao.session)
        series = DailySeries(
            qfq=await self._market.bars_for(symbol),
            latest=await self._dao.latest_sync_run(symbol, now),
        )
        scope = (
            await self._market.research_scope_revision()
            if verified_target_revision is None
            else verified_target_revision
        )
        return build_snapshot(
            symbol,
            now,
            series,
            await self._market.calendar(),
            scope,
            self._parameters,
            verified_only=verified_target_revision is not None,
        )

    async def research_series(
        self,
        symbols: list[str],
        now: datetime,
        calendar: CalendarInput | None,
        *,
        daily: bool,
    ) -> AsyncIterator[tuple[str, dict[str, Any] | None, dict[str, list[dict[str, Any]]]]]:
        """批量读取后逐只计算，只保留最近 120 根日线及同日原价。"""
        scope = await self._market.research_scope_revision() if daily else {}
        expected, _ = expected_session(calendar, now)
        async for symbol, series in self._dao.daily_series(symbols, now):
            if daily:
                snapshot = build_snapshot(
                    symbol,
                    now,
                    series,
                    calendar,
                    scope,
                    self._parameters,
                    verified_only=False,
                )
                trend = snapshot["trend"]
                bars = snapshot["bars"][-120:]
            else:
                trend = None
                bars = closed_bars(series.qfq, now, expected, calendar, verified_only=True)[-120:]
            dates = {row["trade_date"] for row in bars}
            evidence = {
                "qfq": bars,
                "raw": [row for row in series.raw if row["trade_date"] in dates],
            }
            yield symbol, trend, evidence

    async def trends(self, symbols: list[str]) -> list[dict[str, Any]]:
        await begin_read_transaction(self._dao.session)
        calendar = await self._market.calendar()
        return [
            trend
            async for _, trend, _ in self.research_series(
                symbols,
                datetime.now(SHANGHAI),
                calendar,
                daily=True,
            )
            if trend is not None
        ]

    async def target_snapshot(self, symbol: str) -> dict[str, Any]:
        await self._market.known_symbol(symbol)
        return await self.research_snapshot(symbol)

    async def current_forecast(
        self,
        symbol: str,
        expected_revision: str,
        current_parameters: Callable[[], StrategyParameters],
    ) -> TrendForecast:
        await self._market.known_symbol(symbol)
        result = await self.forecast(symbol, expected_revision)
        if result.strategy_profile_hash != current_parameters().fingerprint:
            raise StateConflict("FORECAST_STALE", "预测期间策略参数发生变化，请刷新后重新预测")
        return result

    async def forecast(
        self,
        symbol: str,
        expected_revision: str,
        now: datetime | None = None,
    ) -> TrendForecast:
        snapshot = await self.research_snapshot(symbol, now)
        if snapshot["revision"] != expected_revision:
            raise StateConflict("FORECAST_STALE", "本地资料已变化，请刷新本地结果后重新预测")
        trend = snapshot["trend"]
        warnings = list(trend["quality_warnings"])
        if len({bar["fetched_at"] for bar in snapshot["bars"]}) > 1:
            warnings.append("前复权日线采集批次不一致，需整段重新采集后再预测")
        horizons = []
        if not warnings:
            try:
                horizons = calculate_forecasts([float(bar["close"]) for bar in snapshot["bars"]])
            except ValueError as exc:
                warnings.append(str(exc))
        await refresh_read_transaction(self._dao.session)
        current = await self.research_snapshot(symbol, now)
        if current["revision"] != snapshot["revision"]:
            raise StateConflict(
                "FORECAST_STALE", "预测期间资料或观察范围发生变化，请刷新后重新预测"
            )
        return TrendForecast(
            symbol=symbol,
            status="blocked" if warnings else "ready",
            method_version=METHOD_VERSION,
            fit_window=FIT_WINDOW,
            generated_at=trend["generated_at"],
            data_as_of=trend["data_as_of"],
            source=trend["source"],
            fetched_at=trend["market_status"]["fetched_at"],
            bar_count=len(snapshot["bars"]),
            source_revision=snapshot["revision"],
            strategy_profile_hash=self._parameters.fingerprint,
            horizons=horizons,
            warnings=warnings,
            limitations=[
                "这是历史价格趋势外推，不能识别尚未进入行情的消息或突发变化。",
                "参考范围来自已完成周期的历史误差10%/90%分位，不保证未来覆盖率。",
                "历史诊断使用当前前复权快照，不是点时可交易回测，也不是策略胜率。",
                "误差校正至少需要12个历史样本；历史检验至少5个起点才展示平均误差。",
            ],
        )
