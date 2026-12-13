"""连续竞价窗口的成交量、量比与历史分布。"""

from statistics import median
from typing import Literal

RECENT_WINDOW_MINUTES = (5, 15, 30, 60)
VOLUME_RATIO_THRESHOLDS = {
    "heavy_shrink_max": 0.55,
    "shrink_max": 0.70,
    "expand_min": 1.30,
    "heavy_expand_min": 1.80,
}


def classify_volume_ratio(ratio: float | None) -> str:
    """按试行参考区间分类量比；展示时须与具体数值及双基准并列。"""
    if ratio is None:
        return "待核实"
    if ratio <= VOLUME_RATIO_THRESHOLDS["heavy_shrink_max"]:
        return "显著缩量"
    if ratio <= VOLUME_RATIO_THRESHOLDS["shrink_max"]:
        return "缩量"
    if ratio < VOLUME_RATIO_THRESHOLDS["expand_min"]:
        return "平量"
    if ratio < VOLUME_RATIO_THRESHOLDS["heavy_expand_min"]:
        return "放量"
    return "显著放量"


def continuous_slice_stats(data: dict, day: str, slice_minutes: list[str]) -> dict:
    rows = data["sessions"].get(day, {})
    missing = [minute for minute in slice_minutes if minute not in rows]
    if missing:
        return {"missing": missing, "reason": "分钟不齐"}
    volume = sum(rows[minute]["volume"] for minute in slice_minutes)
    amount = sum(rows[minute]["amount"] for minute in slice_minutes)
    positive = sum(rows[minute]["volume"] > 0 for minute in slice_minutes)
    if "09:31" in slice_minutes and data["source"].startswith("tdx:"):
        auction = data["auctions"].get(day)
        if auction is None:
            return {"missing": [], "reason": "开盘竞价待核实"}
        volume -= auction["volume"]
        amount -= auction["amount"]
        if rows["09:31"]["volume"] <= auction["volume"]:
            positive -= 1
    if positive == 0 or volume <= 0 or amount <= 0:
        return {"reason": "窗口成交充分性待核实", "positive_minutes": positive}
    return {
        "volume_shares": volume,
        "amount_cny": amount,
        "positive_minutes": positive,
        "zero_minutes": len(slice_minutes) - positive,
        "vwap": amount / volume,
    }


HISTORY_PERIODS = (5, 20)


def volume_sample(data: dict, day: str, minutes: list[str]) -> dict:
    if not data["sessions"].get(day):
        return {"reason": data["source_gaps"].get(day, "缺少同源分钟行情")}
    if "09:31" in minutes and day not in data["auctions"]:
        return {"reason": data["source_gaps"].get(day, "开盘竞价待核实")}
    stats = continuous_slice_stats(data, day, minutes)
    if "reason" not in stats:
        positive = stats["positive_minutes"]
        if positive < 2 or positive * 2 < len(minutes):
            stats["reason"] = "窗口成交充分性待核实"
    return stats


def distribution(
    current: dict,
    samples: dict[str, dict],
    size: int,
    field: Literal["volume_shares", "turnover_pct"],
) -> dict:
    # 先固定交易日，再剔除无效样本，避免更早的交易日补位。
    days = list(samples)[-size:]
    gaps = {day: samples[day]["reason"] for day in days if "reason" in samples[day]}
    values = [samples[day][field] for day in days if day not in gaps]
    baseline = median(values) if len(values) == size else None
    reason = None
    ratio = percentile = None
    if baseline is None:
        reason = "历史同窗样本不足"
    elif "reason" in current:
        reason = current["reason"]
    else:
        value = current[field]
        below = sum(v < value for v in values)
        percentile = 100 * (below + 0.5 * values.count(value)) / size
        if baseline > 0:
            ratio = value / baseline
        else:
            reason = "同窗中位数为零"
    return {
        "status": "partial" if reason else "ready",
        "reason": reason,
        "sessions": days,
        "valid_count": len(values),
        "calendar_shortfall": size - len(days),
        "gaps": gaps,
        f"median_{field}": baseline,
        "relative_turnover" if field == "turnover_pct" else "relative_volume": ratio,
        "percentile_pct": percentile,
    }


def historical_windows(
    data: dict,
    target_day: str,
    days: list[str],
    times: list[str],
) -> dict[str, dict]:
    """以同一组连续竞价分钟逐日求和，短窗不跨午休，各周期独立判定。"""
    half = times if times[-1] <= "11:30" else [t for t in times if t >= "13:01"]
    windows = {}
    ranges = {"since_open": times}
    for size in RECENT_WINDOW_MINUTES:
        key = f"{size}m"
        if len(half) < size:
            windows[key] = {
                "status": "insufficient_minutes",
                "available_minutes": len(half),
                "reason": f"本半场仅 {len(half)} 分钟，未满 {size} 分钟",
            }
        else:
            ranges[key] = half[-size:]
    for key, minutes in ranges.items():
        current = volume_sample(data, target_day, minutes)
        samples = {day: volume_sample(data, day, minutes) for day in days}
        periods = {}
        for n in HISTORY_PERIODS:
            period = distribution(current, samples, n, "volume_shares")
            period["relative_volume_label"] = classify_volume_ratio(period["relative_volume"])
            periods[f"{n}d"] = period
        ready = all(period["status"] == "ready" for period in periods.values())
        windows[key] = {
            "status": "ready" if ready else "partial",
            "start_minute": minutes[0],
            "end_minute": minutes[-1],
            "minute_count": len(minutes),
            "current": current,
            "samples": samples,
            "periods": periods,
        }
    return windows
