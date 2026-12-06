"""透明、未经回测的趋势启发式，不访问数据库或执行交易。"""

from collections.abc import Mapping, Sequence
from statistics import mean
from typing import Any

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
