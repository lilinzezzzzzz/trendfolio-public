"""按同一次读取生成图表、数据质量和趋势研究快照。"""

import hashlib
import json
from datetime import datetime
from typing import Annotated, Any

from fastapi import Depends

from app.clock import database_time, timestamp
from app.config import SHANGHAI
from app.dao.market import MarketDao
from app.domain.forecast import FIT_WINDOW, METHOD_VERSION, calculate_forecasts
from app.domain.indicators import calculate
from app.domain.strategy import (
    ACTION_LABELS,
    LABELS,
    STRATEGY_VERSION,
    StrategyParameters,
    action_for,
)
from app.domain.trend import classify
from app.errors import AppError
from app.resources import MarketDaoDep, SettingsDep
from app.schemas.forecast import TrendForecast
from app.schemas.research import CollectionStatus, IndicatorContract, MarketDataStatus
from app.utils.database import begin_read_transaction, refresh_read_transaction

from .market import MarketService, MarketServiceDep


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

    async def _collection_status(
        self,
        symbol: str,
        now: datetime,
        fetched_at: str | None,
    ) -> CollectionStatus:
        row = await self._dao.latest_sync_run(symbol, now)
        # 手工导入晚于采集记录时，不把旧采集的成功/失败套用到新导入的数据上。
        if row is None or (fetched_at and row.created_at < database_time(fetched_at)):
            return CollectionStatus(status="unrecorded", attempted_at=None, detail=None)
        return CollectionStatus(
            status=row.status, attempted_at=timestamp(row.created_at), detail=row.detail[:1500]
        )

    async def research_snapshot(
        self,
        symbol: str,
        now: datetime | None = None,
        *,
        verified_target_revision: int | None = None,
    ) -> dict[str, Any]:
        """返回图表日线和兼容既有趋势字段的同源研究快照。"""
        now = (now or datetime.now(SHANGHAI)).astimezone(SHANGHAI)
        # 图表、指标和采集状态必须取自同一次SQLite读取，而不是分开的请求。
        await begin_read_transaction(self._dao.session)
        stored = await self._market.bars_for(symbol)
        expected, calendar_warning = await self._market.expected_session(now)
        # 日历和时间校验也会排除先前误导入的未来或尚未收盘的日线。
        today_str = now.date().isoformat()
        if expected:
            bars = [b for b in stored if b["trade_date"] <= expected]
        else:
            bars = [
                b
                for b in stored
                if b["trade_date"] < today_str
                or (b["trade_date"] == today_str and (now.hour, now.minute) >= (15, 15))
            ]
        payload = await self._market.calendar()
        if payload:
            calendar_sessions = {d.isoformat() for d in payload.sessions}
            bars = [
                b
                for b in bars
                if not (
                    payload.coverage_start.isoformat()
                    <= b["trade_date"]
                    <= payload.coverage_end.isoformat()
                    and b["trade_date"] not in calendar_sessions
                )
            ]
        if verified_target_revision is not None:
            # 网页预测的指标只使用交易日历已确认且已经收盘的日线。
            bars = [
                bar
                for bar in bars
                if expected and payload and bar["trade_date"] in calendar_sessions
            ]
        excluded = len(stored) - len(bars)
        p = self._parameters
        windows = (p.fast_ma_window, p.slow_ma_window)
        indicators = calculate(bars, strategy_windows=windows)
        result = classify(bars, parameters=p, indicators=indicators)
        previous = classify(bars[:-1], parameters=p) if bars else classify([], parameters=p)
        latest = bars[-1]["trade_date"] if bars else None
        quality = []
        if calendar_warning:
            quality.append(calendar_warning)
        if len(bars) < p.minimum_bars:
            quality.append(f"需要至少{p.minimum_bars}个已收盘交易日的前复权数据")
        if expected and latest != expected:
            quality.append(f"行情未覆盖最近已收盘交易日 {expected}，实际为 {latest or '无'}")
        if bars and len({b["source"] for b in bars}) != 1:
            quality.append("历史序列来源混杂，需重新导入一致数据")
        # 已提供的日历覆盖当前样本时，拒绝存在缺失交易日的序列。
        if payload and bars:
            present = {b["trade_date"] for b in bars}
            required = {
                d.isoformat()
                for d in payload.sessions
                if bars[0]["trade_date"] <= d.isoformat() <= latest
            }
            missing = required - present
            if missing:
                quality.append(f"日历覆盖段中缺少 {len(missing)} 个交易日行情")
        fetched_at = bars[-1]["fetched_at"] if bars else None
        collection = await self._collection_status(symbol, now, fetched_at)
        if collection.status == "failed":
            quality.append("最近一次日线采集失败；本地留存数据不代表本次更新成功")
        is_current = not quality
        state = result["state"]
        confirmed = state != "unknown" and len(bars) >= p.minimum_bars + p.confirmation_closes - 1
        if confirmed:
            confirmed = all(
                classify(bars[:-offset], parameters=p)["state"] == state
                for offset in range(1, p.confirmation_closes)
            )
        action = action_for(state, confirmed, is_current)
        metrics = result["metrics"]
        evidence = []
        if "fast_ma_slope_pct" in metrics:
            structure_label = {"higher": "抬高", "lower": "降低", "mixed": "方向分歧"}[
                metrics["rolling_structure"]
            ]
            evidence = [
                f"前复权收盘 {metrics['close']:.4f}；"
                f"MA{p.fast_ma_window} {metrics['strategy_fast_ma']:.4f}；"
                f"MA{p.slow_ma_window} {metrics['strategy_slow_ma']:.4f}",
                f"近{p.slope_periods}期MA{p.fast_ma_window}变化 "
                f"{metrics['fast_ma_slope_pct']:.2f}%；"
                f"MA{p.slow_ma_window}变化 {metrics['slow_ma_slope_pct']:.2f}%",
                f"相邻{p.structure_window}日窗口高低点结构："
                f"{structure_label}；"
                f"距60日收盘高点 {metrics['drawdown60_pct']:.2f}%",
            ]
        if not bars:
            status = "no_data"
        elif collection.status == "failed":
            status = "collection_failed"
        elif quality:
            status = "needs_verification"
        else:
            status = "ready"
        labels = {
            "no_data": "暂无已收盘日线",
            "collection_failed": "日线采集失败，正在查看本地留存日线",
            "needs_verification": "日线条件待核实",
            "ready": "已覆盖最近应完成交易日",
        }
        market_status = MarketDataStatus(
            status=status,
            label=labels[status],
            data_as_of=latest,
            expected_session=expected,
            source=bars[-1]["source"] if bars else None,
            fetched_at=fetched_at,
            cached_after_failure=bool(bars and collection.status == "failed"),
            excluded_bar_count=excluded,
            collection=collection,
            warnings=quality,
        )
        analysis = {
            "symbol": symbol,
            "strategy_version": STRATEGY_VERSION,
            "generated_at": now.isoformat(),
            "data_as_of": latest,
            "expected_session": expected,
            "bar_count": len(bars),
            "source": bars[-1]["source"] if bars else None,
            **result,
            "state_label": LABELS[state],
            "previous_state": previous["state"],
            "confirmed": confirmed,
            "confirmation_closes": p.confirmation_closes,
            "strategy_profile_hash": p.fingerprint,
            "strategy_parameters": vars(p),
            "is_current_verified": is_current,
            "action": action,
            "action_label": ACTION_LABELS[action],
            "evidence": evidence,
            "quality_warnings": quality,
            "invalidation": (
                "收复失守区域、均线方向及高低点结构发生变化时重新评估；不预设固定卖出日。"
            ),
            "limitations": [
                "未做样本外回测；均线与高低点均来自同一价格序列，并非独立证据。",
                f"中期背景使用{p.slow_ma_window}日均线，周线结构、估值、成分股与指数交叉验证尚未实现。",
                f"连续{p.confirmation_closes}日同状态仅表示规则重复满足，不能保证下一日走势；不自动执行或连续累加减仓。",
                "交易日历来源由用户确认；已核对数据完整性不等于已证实上游数据准确。",
            ],
            "indicator_contract": IndicatorContract(strategy_ma_windows=windows).model_dump(
                mode="json"
            ),
            "key_levels": [level.model_dump() for level in indicators.key_levels],
            "market_status": market_status.model_dump(mode="json"),
        }
        revision_material = {
            "symbol": symbol,
            "bars": bars,
            "strategy": p.fingerprint,
            "market_status": market_status.model_dump(),
            "scope": await self._market.research_scope_revision()
            if verified_target_revision is None
            else verified_target_revision,
        }
        revision = hashlib.sha256(
            json.dumps(revision_material, sort_keys=True).encode(),
        ).hexdigest()
        return {
            "revision": revision,
            "trend": analysis,
            "bars": [
                {**bar, **point.model_dump()}
                for bar, point in zip(bars, indicators.rows, strict=True)
            ],
        }

    async def analyze(self, symbol: str, now: datetime | None = None) -> dict[str, Any]:
        return (await self.research_snapshot(symbol, now))["trend"]

    async def forecast(
        self,
        symbol: str,
        expected_revision: str,
        now: datetime | None = None,
    ) -> TrendForecast:
        snapshot = await self.research_snapshot(symbol, now)
        if snapshot["revision"] != expected_revision:
            raise AppError("FORECAST_STALE", "本地资料已变化，请刷新本地结果后重新预测", 409)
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
            raise AppError(
                "FORECAST_STALE",
                "预测期间资料或观察范围发生变化，请刷新后重新预测",
                409,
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


def new_trend_service(
    dao: MarketDaoDep, market: MarketServiceDep, settings: SettingsDep
) -> TrendService:
    return TrendService(dao=dao, market=market, parameters=settings.research.strategy.parameters())


TrendServiceDep = Annotated[TrendService, Depends(new_trend_service)]
