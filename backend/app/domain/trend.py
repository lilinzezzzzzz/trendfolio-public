"""透明、未经回测的趋势启发式，不访问数据库或执行交易。"""

from collections.abc import Mapping, Sequence
from statistics import mean
from typing import Any

from app.schemas.market import CalendarInput

from .indicators import DailyIndicators, calculate
from .strategy import DEFINITIONS, StrategyParameters


def classify(
    bars: Sequence[Mapping[str, str]],
    *,
    parameters: StrategyParameters,
    indicators: DailyIndicators | None = None,
) -> dict[str, Any]:
    indicators = indicators or calculate(
        bars, strategy_windows=(parameters.fast_ma_window, parameters.slow_ma_window)
    )
    if len(bars) < parameters.minimum_bars:
        return {
            "state": "unknown",
            "short_trend": "unknown",
            "medium_trend": "unknown",
            "metrics": indicators.metrics,
        }
    close = [float(x["close"]) for x in bars]
    p = parameters
    fast, slow = p.fast_ma_window, p.slow_ma_window
    lag, window = p.slope_periods, p.structure_window
    fast_ma, slow_ma = mean(close[-fast:]), mean(close[-slow:])
    old_fast, old_slow = mean(close[-fast - lag : -lag]), mean(close[-slow - lag : -lag])
    s_fast, s_slow = fast_ma / old_fast - 1, slow_ma / old_slow - 1
    high_now = max(float(x["high"]) for x in bars[-window:])
    high_old = max(float(x["high"]) for x in bars[-2 * window : -window])
    low_now = min(float(x["low"]) for x in bars[-window:])
    low_old = min(float(x["low"]) for x in bars[-2 * window : -window])
    structure_up = high_now > high_old and low_now > low_old
    structure_down = high_now < high_old and low_now < low_old
    last = close[-1]
    threshold = p.slope_threshold_pct / 100
    fast_up, slow_up = s_fast > threshold and last > fast_ma, s_slow > threshold and last > slow_ma
    fast_down, slow_down = (
        s_fast < -threshold and last < fast_ma,
        s_slow < -threshold and last < slow_ma,
    )
    features = {
        "fast_up": fast_up,
        "fast_down": fast_down,
        "slow_up": slow_up,
        "slow_down": slow_down,
        "fast_below_slow": fast_ma < slow_ma,
        "fast_above_slow": fast_ma > slow_ma,
        "structure_up": structure_up,
        "structure_down": structure_down,
        "below_fast": last < fast_ma,
        "not_structure_down": not structure_down,
        "below_previous_low": last < low_old,
    }
    state = next(definition.state for definition in DEFINITIONS if definition.matches(features))
    peak = max(close[-60:])
    return {
        "state": state,
        "short_trend": "up" if fast_up else "down" if fast_down else "mixed",
        "medium_trend": "up" if slow_up else "down" if slow_down else "mixed",
        "metrics": {
            **indicators.metrics,
            "strategy_fast_ma": round(fast_ma, 6),
            "strategy_slow_ma": round(slow_ma, 6),
            "fast_ma_slope_pct": round(s_fast * 100, 4),
            "slow_ma_slope_pct": round(s_slow * 100, 4),
            "rolling_structure": "higher"
            if structure_up
            else "lower"
            if structure_down
            else "mixed",
            "return20_pct": round((last / close[-21] - 1) * 100, 4),
            "drawdown60_pct": round((last / peak - 1) * 100, 4),
        },
    }


def quality_warnings(
    bars: Sequence[Mapping[str, str]],
    p: StrategyParameters,
    payload: CalendarInput | None,
    expected: str | None,
    calendar_warning: str | None,
    *,
    collection_failed: bool,
) -> list[str]:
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
    if payload and bars and latest is not None:
        present = {b["trade_date"] for b in bars}
        required = {
            d.isoformat()
            for d in payload.sessions
            if bars[0]["trade_date"] <= d.isoformat() <= latest
        }
        missing = required - present
        if missing:
            quality.append(f"日历覆盖段中缺少 {len(missing)} 个交易日行情")
    if collection_failed:
        quality.append("最近一次日线采集失败；本地留存数据不代表本次更新成功")
    return quality


def confirmed_trend(
    bars: Sequence[Mapping[str, str]],
    state: str,
    p: StrategyParameters,
) -> bool:
    confirmed = state != "unknown" and len(bars) >= p.minimum_bars + p.confirmation_closes - 1
    if confirmed:
        confirmed = all(
            classify(bars[:-offset], parameters=p)["state"] == state
            for offset in range(1, p.confirmation_closes)
        )
    return confirmed
