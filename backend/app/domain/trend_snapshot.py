"""以给定时点、范围和日线构建可复核的研究快照。"""

from datetime import datetime
from typing import Any

from app.domain.indicators import calculate
from app.domain.market_time import closed_bars, expected_session
from app.domain.materials import DailySeries, SyncAttempt
from app.domain.strategy import (
    ACTION_LABELS,
    LABELS,
    STRATEGY_VERSION,
    StrategyParameters,
    action_for,
)
from app.domain.trend import classify, confirmed_trend, quality_warnings
from app.schemas.market import CalendarInput
from app.schemas.research import CollectionStatus, IndicatorContract, MarketDataStatus
from app.utils.hashing import json_sha256


def collection_status(row: SyncAttempt | None, fetched_at: str | None) -> CollectionStatus:
    # 手工导入晚于采集记录时，不把旧采集的成功/失败套用到新导入的数据上。
    if row is None or (fetched_at and row.created_at < datetime.fromisoformat(fetched_at)):
        return CollectionStatus(status="unrecorded", attempted_at=None, detail=None)
    return CollectionStatus(
        status=row.status,
        attempted_at=row.created_at.isoformat(timespec="microseconds"),
        detail=row.detail,
    )


def build_snapshot(
    symbol: str,
    now: datetime,
    series: DailySeries,
    payload: CalendarInput | None,
    scope: dict[str, int] | int,
    p: StrategyParameters,
    *,
    verified_only: bool,
) -> dict[str, Any]:
    stored = series.qfq
    expected, calendar_warning = expected_session(payload, now)
    bars = closed_bars(
        stored,
        now,
        expected,
        payload,
        verified_only=verified_only,
    )
    excluded = len(stored) - len(bars)
    windows = (p.fast_ma_window, p.slow_ma_window)
    indicators = calculate(bars, strategy_windows=windows)
    result = classify(bars, parameters=p, indicators=indicators)
    previous = classify(bars[:-1], parameters=p) if bars else classify([], parameters=p)
    latest = bars[-1]["trade_date"] if bars else None
    fetched_at = bars[-1]["fetched_at"] if bars else None
    collection = collection_status(series.latest, fetched_at)
    quality = quality_warnings(
        bars,
        p,
        payload,
        expected,
        calendar_warning,
        collection_failed=collection.status == "failed",
    )
    is_current = not quality
    state = result["state"]
    confirmed = confirmed_trend(bars, state, p)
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
        "scope": scope,
    }
    revision = json_sha256(revision_material)
    return {
        "revision": revision,
        "trend": analysis,
        "bars": [
            {**bar, **point.model_dump()} for bar, point in zip(bars, indicators.rows, strict=True)
        ],
    }
