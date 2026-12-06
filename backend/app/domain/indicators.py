"""只使用已筛选的完整日线计算指标；不访问行情源，也不产生交易信号。"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import mean

from ..schemas.research import IndicatorPoint, KeyLevel


@dataclass
class DailyIndicators:
    rows: list[IndicatorPoint]
    metrics: dict[str, float | None]
    key_levels: list[KeyLevel]


def moving_average(values: Sequence[float], window: int) -> list[float | None]:
    return [
        None if i + 1 < window else round(mean(values[i + 1 - window : i + 1]), 6)
        for i in range(len(values))
    ]


def key_level(bars: Sequence[Mapping[str, str]], window: int) -> KeyLevel:
    sample = bars[-window:]
    if len(sample) < window:
        return KeyLevel(
            window=window,
            sample_count=len(sample),
            high=None,
            high_date=None,
            low=None,
            low_date=None,
            distance_high_pct=None,
            distance_low_pct=None,
        )
    # 反序遍历使相同高/低价稳定地选中最近日期。
    high_bar = max(reversed(sample), key=lambda b: float(b["high"]))
    low_bar = min(reversed(sample), key=lambda b: float(b["low"]))
    high, low = float(high_bar["high"]), float(low_bar["low"])
    close = float(sample[-1]["close"])
    return KeyLevel(
        window=window,
        sample_count=window,
        high=high,
        high_date=high_bar["trade_date"],
        low=low,
        low_date=low_bar["trade_date"],
        distance_high_pct=round((close / high - 1) * 100, 4),
        distance_low_pct=round((close / low - 1) * 100, 4),
    )


def calculate(
    bars: Sequence[Mapping[str, str]], *, strategy_windows: tuple[int, int] | None = None
) -> DailyIndicators:
    closes = [float(b["close"]) for b in bars]
    volumes = [float(b["volume"]) for b in bars]
    windows = sorted({5, 10, 20, 30, 60, *(strategy_windows or ())})
    averages = {window: moving_average(closes, window) for window in windows}
    rows = []
    for i, bar in enumerate(bars):
        previous_volume = mean(volumes[i - 20 : i]) if i >= 20 else None
        rows.append(
            IndicatorPoint(
                trade_date=bar["trade_date"],
                ma5=averages[5][i],
                ma10=averages[10][i],
                ma20=averages[20][i],
                ma30=averages[30][i],
                ma60=averages[60][i],
                strategy_fast_ma=averages[strategy_windows[0]][i] if strategy_windows else None,
                strategy_slow_ma=averages[strategy_windows[1]][i] if strategy_windows else None,
                volume_mean20_prior=round(previous_volume, 6)
                if previous_volume is not None
                else None,
            )
        )
    metrics: dict[str, float | None] = {
        "close": closes[-1] if closes else None,
        "volume": volumes[-1] if volumes else None,
        "volume_mean20_prior": rows[-1].volume_mean20_prior if rows else None,
        "volume_ratio20": None,
    }
    if strategy_windows:
        for name, window in zip(
            ("strategy_fast_ma", "strategy_slow_ma"), strategy_windows, strict=True
        ):
            metrics[name] = averages[window][-1] if closes else None
    for window, values in averages.items():
        average = values[-1] if values else None
        metrics[f"ma{window}"] = average
        metrics[f"distance_ma{window}_pct"] = (
            round((closes[-1] / average - 1) * 100, 4) if average else None
        )
    if len(volumes) >= 21:
        previous_volume = mean(volumes[-21:-1])
        if previous_volume > 0:
            metrics["volume_ratio20"] = round(volumes[-1] / previous_volume, 4)
    return DailyIndicators(rows, metrics, [key_level(bars, window) for window in (20, 60)])
