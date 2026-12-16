"""按同一组分钟归集价格、连续竞价量额和通达信主动成交。"""

import math

from app.domain.intraday import flow_ranges, half_minutes, volume_phases
from app.domain.intraday_retests import MinutePoint, high_retests
from app.domain.volume_windows import (
    RECENT_WINDOW_MINUTES,
    VOLUME_RATIO_THRESHOLDS,
    classify_volume_ratio,
    volume_sample,
)


def period_minutes(times: list[str]) -> dict[str, list[str]]:
    """以预期时钟确定窗口。即使缺少分钟也不向前补位。"""
    half = half_minutes(times)
    periods = {"since_open": times}
    if half[0] == "13:01":
        periods["morning"] = [t for t in times if t <= "11:30"]
        periods["afternoon"] = half
    for size in RECENT_WINDOW_MINUTES:
        if len(half) >= size:
            periods[f"{size}m"] = half[-size:]
    if len(half) >= 60:
        hour = half[-60:]
        for i in range(4):
            periods[f"quarter_{i + 1}"] = hour[i * 15 : (i + 1) * 15]
    for end, (start, _) in flow_ranges(times).items():
        periods[end] = [t for t in half if start <= t <= end]
    return periods


def _continuous_values(data: dict, day: str, minute: str) -> tuple[float, float] | None:
    row = data["sessions"].get(day, {}).get(minute)
    if row is None:
        return None
    volume, amount = row["volume"], row["amount"]
    if minute == "09:31":
        auction = data["auctions"].get(day)
        if not auction:
            return None
        if data["source"].startswith("tdx:"):
            volume -= auction["volume"]
            amount -= auction["amount"]
    if volume < 0 or amount < 0:
        return None
    return volume, amount


def _price_path(data: dict, day: str, times: list[str]) -> list[MinutePoint]:
    """逐分钟更新累计均价。缺口后仍展示局部价格，不把缺量当作零。"""
    path = []
    rows = data["sessions"].get(day, {})
    total_volume = total_amount = 0.0
    complete = True
    for minute in times:
        row = rows.get(minute, {})
        point: MinutePoint = {
            "minute": minute,
            "close": row.get("close"),
            "high": row.get("high"),
            "low": row.get("low"),
        }
        values = _continuous_values(data, day, minute)
        if values is None:
            complete = False
        else:
            volume, amount = values
            point.update(volume_shares=volume, amount_cny=amount)
            total_volume += volume
            total_amount += amount
            if complete and total_volume > 0 and total_amount > 0:
                point["vwap"] = total_amount / total_volume
        path.append(point)
    return path


def _minute_flows(
    path: list[MinutePoint],
    ticks: dict,
    covered: set[str],
    uncertain: set[str],
) -> None:
    """按原分钟绑定方向金额。缺方向不影响价格，已核实的单侧零额仍保留。"""
    amounts = ticks.get("by_minute", {})
    for point in path:
        minute = point["minute"]
        flow = amounts.get(minute)
        if not ticks.get("pages_verified"):
            point["flow_gap"] = "分笔分页未核实"
        elif minute in uncertain:
            point["flow_gap"] = "分钟存在未核实方向"
        elif minute not in covered or not flow:
            point["flow_gap"] = "缺少分钟分笔"
        elif any(
            not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0
            for value in (flow.get("buy_cny"), flow.get("sell_cny"), flow.get("neutral_cny"))
        ):
            point["flow_gap"] = "分钟方向金额无效"
        else:
            point["buy_cny"] = flow["buy_cny"]
            point["sell_cny"] = flow["sell_cny"]
            point["neutral_cny"] = flow["neutral_cny"]
            point["net_amount_cny"] = round(flow["buy_cny"] - flow["sell_cny"], 2)


def _price_stats(rows: dict, minutes: list[str], prior: str | None) -> dict:
    start, end = minutes[0], minutes[-1]
    opening = rows.get(start, {}).get("open")
    p0 = rows.get(prior, {}).get("close") if prior else opening
    close = rows.get(end, {}).get("close")
    result = {
        "start": start,
        "end": end,
        "open": opening,
        "close": close,
        "p0": p0,
        "prior_minute": prior,
    }
    missing = [t for t in minutes if t not in rows]
    if missing:
        return {**result, "price_gap": "缺分钟 " + "、".join(missing)}
    high_at = max(minutes, key=lambda t: rows[t]["high"])
    low_at = min(minutes, key=lambda t: rows[t]["low"])
    high, low = rows[high_at]["high"], rows[low_at]["low"]
    result.update(
        high=high,
        high_at=high_at,
        low=low,
        low_at=low_at,
        from_high_pct=100 * (close / high - 1),
        from_low_pct=100 * (close / low - 1),
        position_pct=100 * (close - low) / (high - low) if high > low else None,
    )
    if not p0:
        result["price_gap"] = "缺少前一分钟收价" if prior else "缺少首分钟开盘价"
    else:
        result["change_bp"] = (close / p0 - 1) * 10000
    return result


def _side_response(result: dict, flow: dict) -> None:
    """分侧检查分母。最低可核实金额以窗内低价的一手成交为界。"""
    result.update(
        buy_cny=flow["buy"]["amount_cny"],
        sell_cny=flow["sell"]["amount_cny"],
        neutral_cny=flow["neutral"]["amount_cny"],
        net_amount_cny=flow["net_amount_cny"],
        buy_ratio_pct=flow["buy_ratio_pct"],
    )
    for side, sign in (("buy", 1), ("sell", -1)):
        amount = result[f"{side}_cny"]
        reason = result.get("flow_gap") or result.get("price_gap") or result.get("volume_gap")
        if not reason:
            if not math.isfinite(amount) or amount < 0:
                reason = "方向金额无效"
            elif amount == 0:
                reason = "方向成交额为零"
            elif amount + 0.005 < result["low"] * 100:
                reason = "金额不足窗内最低价一手"
        if reason:
            result[f"{side}_gap"] = reason
        else:
            result[f"{side}_bp_per_100m_cny"] = sign * result["change_bp"] * 1e8 / amount


def _add_volume(result: dict, sample: dict, reference: dict, prefix: str) -> None:
    if "reason" in reference or "reason" in sample:
        result[f"{prefix}_gap"] = reference.get("reason") or sample["reason"]
        return
    ratio = sample["volume_shares"] / reference["volume_shares"]
    result[f"{prefix}_ratio"] = ratio
    result[f"{prefix}_label"] = classify_volume_ratio(ratio)


def _expansions(
    data: dict,
    day: str,
    times: list[str],
    path: list[MinutePoint],
) -> list[dict]:
    """以当时可见的前窗为参照，上午和午后分别检查，不回填后续高低点。"""
    points = {p["minute"]: p for p in path}
    events = []
    for session in ([t for t in times if t <= "11:30"], [t for t in times if t >= "13:01"]):
        if not session:
            continue
        for phase in volume_phases(data, day, None, session):
            ratio = phase.get("local_ratio")
            if ratio is None or ratio < VOLUME_RATIO_THRESHOLDS["heavy_expand_min"]:
                continue
            end = phase["end"]
            prior = points[session[session.index(phase["start"]) - 1]]["close"]
            point = points[end]
            events.append(
                {
                    "start": phase["start"],
                    "end": end,
                    "volume_shares": phase["volume_shares"],
                    "local_ratio": ratio,
                    "close": point["close"],
                    "change_bp": (point["close"] / prior - 1) * 10000,
                    "vwap": point.get("vwap"),
                },
            )
    return events


def intraday_trend(
    data: dict,
    day: str,
    previous: str | None,
    times: list[str],
    evidence: dict,
) -> dict:
    """开盘累计跨半场；其他时段的起价和环比严格限于同一半场。"""
    rows = data["sessions"].get(day, {})
    half = half_minutes(times)
    periods = {}
    ticks = evidence.get("current") or {}
    covered = set(ticks.get("traded_minutes", []))
    uncertain = set(ticks.get("uncertain_minutes", []))
    path = _price_path(data, day, times)
    _minute_flows(path, ticks, covered, uncertain)
    active = {p["minute"] for p in path if p.get("volume_shares", 0) > 0}
    for key, minutes in period_minutes(times).items():
        start = times.index(minutes[0])
        prior = times[start - 1] if start and minutes[0] != "13:01" else None
        result = _price_stats(rows, minutes, prior)
        periods[key] = result
        sample = volume_sample(data, day, minutes)
        if "reason" in sample:
            result["volume_gap"] = sample["reason"]
        for field in ("volume_shares", "amount_cny", "vwap"):
            result[field] = sample.get(field)
        if "reason" not in sample:
            result["deviation_pct"] = (result["close"] / sample["vwap"] - 1) * 100
            if "change_bp" in result:
                result["bp_per_100m_cny"] = result["change_bp"] * 1e8 / sample["amount_cny"]
        if previous:
            _add_volume(result, sample, volume_sample(data, previous, minutes), "yesterday")
        else:
            result["yesterday_gap"] = "缺少上一交易日"
        if key.endswith("m") or key.startswith("quarter_") or ":" in key:
            n = len(minutes)
            pos = half.index(minutes[0])
            if pos >= n:
                local = volume_sample(data, day, half[pos - n : pos])
                _add_volume(result, sample, local, "local")
            else:
                result["local_gap"] = "缺少同半场等长前窗"

        flow = ticks.get("by_recent_window", {}).get(key)
        uncovered = [t for t in minutes if t in active and t not in covered]
        if not ticks.get("pages_verified") or not flow or not flow["total_shares"]:
            result["flow_gap"] = evidence.get("gaps", {}).get(day, "缺少完整同窗分笔")
        elif uncertain.intersection(minutes):
            result["flow_gap"] = "同窗存在未核实方向"
        elif uncovered:
            result["flow_gap"] = "分笔未覆盖成交分钟 " + "、".join(uncovered)
        else:
            _side_response(result, flow)
    full = periods["since_open"]
    previous_close = evidence.get("previous_close")
    if previous_close and full.get("close"):
        full["from_previous_pct"] = (full["close"] / previous_close - 1) * 100
    if full.get("vwap") and len(path) > 1 and path[-2].get("vwap"):
        full["vwap_delta"] = full["vwap"] - path[-2]["vwap"]
    return {
        "previous_day": previous,
        "previous_close": previous_close,
        "previous_gap": None if previous_close else "缺少可比的冻结未复权昨收",
        "half_minutes": len(half),
        "periods": periods,
        "path": path,
        "high_retests": high_retests(path),
        "expansions": _expansions(data, day, times, path),
    }
