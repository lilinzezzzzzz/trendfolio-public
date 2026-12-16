"""同半场相邻试高的等长切片。只比较已发生的价格和成交，不推定波段或信号。"""

from typing import NotRequired, TypedDict


class MinutePoint(TypedDict):
    minute: str
    high: float | None
    low: float | None
    close: float | None
    volume_shares: NotRequired[float]
    amount_cny: NotRequired[float]
    vwap: NotRequired[float]
    buy_cny: NotRequired[float]
    sell_cny: NotRequired[float]
    neutral_cny: NotRequired[float]
    net_amount_cny: NotRequired[float]
    flow_gap: NotRequired[str]


class RetestWindow(TypedDict):
    start: str
    end: str
    high: float
    close: float
    buy_cny_per_minute: float | None
    sell_cny_per_minute: float | None
    flow_gap: str | None


class HighRetest(TypedDict):
    available_at: str
    first: RetestWindow
    pullback: RetestWindow
    retest: RetestWindow
    follow_up: RetestWindow
    buy_decay_pct: float | None
    high_change_pct: float
    retest_base_close: float
    retained_gain_pct: float | None


def _leg(left: MinutePoint, right: MinutePoint) -> RetestWindow:
    """仅调用于高低收完整、两分钟均有成交的片段。"""
    assert left["high"] is not None and right["high"] is not None and right["close"] is not None
    gap = left.get("flow_gap") or right.get("flow_gap")
    return {
        "start": left["minute"],
        "end": right["minute"],
        "high": max(left["high"], right["high"]),
        "close": right["close"],
        "buy_cny_per_minute": None if gap else (left["buy_cny"] + right["buy_cny"]) / 2,
        "sell_cny_per_minute": None if gap else (left["sell_cny"] + right["sell_cny"]) / 2,
        "flow_gap": gap,
    }


def _compare(path: list[MinutePoint], first_end: int, retest_end: int) -> HighRetest:
    first = _leg(path[first_end - 1], path[first_end])
    retest = _leg(path[retest_end - 1], path[retest_end])
    follow_up = _leg(path[retest_end + 1], path[retest_end + 2])
    base = path[retest_end - 2]["close"]
    assert base is not None
    gain = retest["high"] - base
    first_buy = first["buy_cny_per_minute"]
    next_buy = retest["buy_cny_per_minute"]
    decay = None
    if first_buy and next_buy is not None:
        decay = 100 * (1 - next_buy / first_buy)
    return {
        "available_at": follow_up["end"],
        "first": first,
        "pullback": _leg(path[first_end + 1], path[first_end + 2]),
        "retest": retest,
        "follow_up": follow_up,
        "buy_decay_pct": decay,
        "high_change_pct": 100 * (retest["high"] / first["high"] - 1),
        "retest_base_close": base,
        "retained_gain_pct": 100 * (follow_up["close"] - base) / gain if gain > 0 else None,
    }


def high_retests(path: list[MinutePoint]) -> list[HighRetest]:
    """局部高点取先升后降的平台末分钟。等再攻后两分钟完成才追加，禁止回填。"""
    results: list[HighRetest] = []
    previous_high: float | None = None
    rising = False
    last_peak: int | None = None
    pending: tuple[int, int] | None = None
    for i, point in enumerate(path):
        high = point["high"]
        if (
            point["close"] is None
            or point["low"] is None
            or point.get("volume_shares", 0) <= 0
            or point.get("amount_cny", 0) <= 0
        ):
            high = None
        if point["minute"] == "13:01" or high is None:
            previous_high, rising, last_peak, pending = None, False, None, None
        if high is None:
            continue
        if pending is not None:
            results.append(_compare(path, *pending))
            pending = None
        if previous_high is not None and high != previous_high:
            if rising and high < previous_high:
                peak = i - 1
                # 每次试高取截至峰值的两分钟和紧随的两分钟，四段不能重叠。
                if last_peak is not None and peak - last_peak >= 4:
                    pending = (last_peak, peak)
                last_peak = peak
            rising = high > previous_high
        previous_high = high
    return results
