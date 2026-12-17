"""ETF 连续竞价的量价计算。所有时段共享价格基准、份额口径与同窗比较。"""

from app.domain.volume_windows import (
    RECENT_WINDOW_MINUTES,
    VOLUME_RATIO_THRESHOLDS,
    classify_volume_ratio,
    continuous_slice_stats,
)

PRICE_TREND_FLAT_THRESHOLD_PCT = 0.15


def classify_price_trend(return_pct: float | None) -> str:
    """按窗口净涨跌幅分类客观方向标签（上涨 / 下跌 / 震荡横盘）。"""
    if return_pct is None:
        return "待核实"
    if return_pct > PRICE_TREND_FLAT_THRESHOLD_PCT:
        return "上涨"
    if return_pct < -PRICE_TREND_FLAT_THRESHOLD_PCT:
        return "下跌"
    return "震荡横盘"


def _basis_gap(previous: str | None, today: str, changes: list[str] | None) -> str | None:
    if previous is None:
        return "缺少上一交易日"
    if changes is None:
        return "标的资料未登记份额变更口径"
    if any(previous < event <= today for event in changes):
        return "与上一交易日跨份额变更，成交量口径待核实"
    return None


def volume_window(data: dict, day: str, times: list[str]) -> dict:
    rows = data["sessions"].get(day, {})
    missing = [t for t in times if t not in rows]
    auction = data["auctions"].get(day)
    if missing or auction is None:
        return {"missing": missing, "reason": "分钟不齐" if missing else "开盘竞价待核实"}
    volume = sum(rows[t]["volume"] for t in times)
    amount = sum(rows[t]["amount"] for t in times)
    positive = sum(rows[t]["volume"] > 0 for t in times)
    if data["source"].startswith("tdx:"):
        volume -= auction["volume"]
        amount -= auction["amount"]
        if rows["09:31"]["volume"] <= auction["volume"]:
            positive -= 1
    if positive < 2 or positive * 2 < len(times) or volume <= 0 or amount <= 0:
        return {"reason": "窗口成交充分性待核实", "positive_minutes": positive}
    return {
        "volume_shares": volume,
        "amount_cny": amount,
        "positive_minutes": positive,
        "zero_minutes": len(times) - positive,
        "vwap": amount / volume,
    }


def summarize(
    data: dict, days: list[str], times: list[str], basis_changes: list[str] | None
) -> dict:
    target = days[-1]
    previous = days[-2] if len(days) > 1 else None
    windows = {day: volume_window(data, day, times) for day in days[-2:]}
    reference = None
    if previous is not None:
        prior_window = windows[previous]
        gap = _basis_gap(previous, target, basis_changes)
        if gap:
            prior_window["reason"] = gap
        if "reason" not in prior_window:
            reference = prior_window["volume_shares"]
    today = windows[target]
    ratio = (
        today["volume_shares"] / reference
        if reference is not None and "reason" not in today
        else None
    )
    return {
        "windows": windows,
        "previous_volume_shares": reference,
        "relative_volume": ratio,
        "relative_volume_label": classify_volume_ratio(ratio),
    }


def compare_prices_since_open(data: dict, days: list[str], times: list[str]) -> dict:
    """按两日各自开盘价比较同窗连续竞价涨跌与振幅。"""
    windows = {}
    for day in days:
        rows = data["sessions"].get(day, {})
        missing = [minute for minute in times if minute not in rows]
        if missing:
            windows[day] = {"missing": missing, "reason": "价格分钟不齐"}
            continue
        price = _slice_price_metrics(rows, times, None)
        if price is None:
            windows[day] = {"missing": [], "reason": "首分钟开盘价缺失"}
            continue
        windows[day] = {key: value for key, value in price.items() if key not in ("p0", "p0_type")}

    result = {
        "first_minute": times[0],
        "last_minute": times[-1],
        "windows": windows,
        "return_delta_pp": None,
        "range_delta_pp": None,
    }
    if len(days) == 2 and all("reason" not in window for window in windows.values()):
        previous = windows[days[0]]
        current = windows[days[1]]
        result["return_delta_pp"] = round(current["return_pct"] - previous["return_pct"], 6)
        result["range_delta_pp"] = round(current["range_pct"] - previous["range_pct"], 6)
    return result


def _slice_price_metrics(
    rows: dict, slice_minutes: list[str], prior_minute: str | None
) -> dict | None:
    if any(minute not in rows for minute in slice_minutes):
        return None
    start_m, end_m = slice_minutes[0], slice_minutes[-1]
    p0: float | None = None
    p0_type = "window_open"
    if prior_minute is not None:
        prior_close = rows.get(prior_minute, {}).get("close")
        if prior_close is None or prior_close <= 0:
            return None
        p0 = prior_close
        p0_type = "prior_close"
    if p0 is None:
        opening = rows[start_m].get("open")
        if opening is None or opening <= 0:
            return None
        p0 = opening
    opening_val = rows[start_m].get("open")
    close = rows[end_m]["close"]
    high = max(rows[minute]["high"] for minute in slice_minutes)
    low = min(rows[minute]["low"] for minute in slice_minutes)
    span = high - low
    close_position_pct = round(100 * (close - low) / span, 2) if span > 0 else None
    pullback_ratio_pct = round(100 * (high - close) / span, 2) if span > 0 else None
    lower_shadow_ratio_pct = (
        round(100 * (min(opening_val, close) - low) / span, 2)
        if span > 0 and opening_val is not None
        else None
    )
    return_pct = round(100 * (close - p0) / p0, 6)
    return {
        "p0": p0,
        "p0_type": p0_type,
        "open": opening_val,
        "close": close,
        "high": high,
        "low": low,
        "return_pct": return_pct,
        "trend": classify_price_trend(return_pct),
        "range_pct": round(100 * (high - low) / p0, 6),
        "close_position_pct": close_position_pct,
        "pullback_ratio_pct": pullback_ratio_pct,
        "lower_shadow_ratio_pct": lower_shadow_ratio_pct,
    }


class _WindowMetrics:
    """一次计算共用一份标的、对照行情和交易日口径，不跨请求保存数据。"""

    def __init__(
        self,
        target: dict | None,
        comparison: dict | None,
        days: list[str],
        basis_changes: list[str] | None,
    ) -> None:
        self.target = target or {}
        self.day = days[-1]
        self.previous = days[-2] if len(days) > 1 else None
        self.rows = target["sessions"].get(self.day, {}) if target else {}
        self.previous_rows = (
            target["sessions"].get(self.previous, {}) if target and self.previous else {}
        )
        self.benchmark = comparison["prices"] if comparison else {}
        self.basis_gap = _basis_gap(self.previous, self.day, basis_changes)

    def _previous_metrics(
        self, minutes: list[str], prior: str | None, current: dict, *, rolling: bool
    ) -> dict:
        # 份额发生变化时停用量比，但仍可比较价格。
        volume = ratio = None
        reason = self.basis_gap
        if self.previous is not None and reason is None:
            stats = continuous_slice_stats(self.target, self.previous, minutes)
            reason = stats.get("reason")
            if not reason:
                volume = stats["volume_shares"]
                ratio = round(current["volume_shares"] / volume, 6)
        price = _slice_price_metrics(self.previous_rows, minutes, prior)
        result = {
            "previous_session": self.previous,
            "previous_session_volume_shares": volume,
            "previous_session_ratio": ratio,
            "previous_session_label": classify_volume_ratio(ratio),
            "previous_session_reason": reason,
            "previous_session_return_pct": price["return_pct"] if price else None,
        }
        if rolling:
            result.update(
                previous_session_range_pct=price["range_pct"] if price else None,
                return_delta_pp=round(current["return_pct"] - price["return_pct"], 6)
                if price
                else None,
                range_delta_pp=round(current["range_pct"] - price["range_pct"], 6)
                if price
                else None,
            )
        return result

    def _local_metrics(self, half: list[str], size: int, current: dict) -> dict:
        result = {
            "local_window": None,
            "local_volume_shares": None,
            "local_ratio": None,
            "local_label": "不适用",
            "local_reason": None,
            "local_low": None,
            "local_range_pct": None,
            "low_vs_local_low": None,
            "range_vs_local_ratio": None,
        }
        if len(half) < 2 * size:
            result["local_reason"] = (
                f"当前连续半场仅 {len(half)} 分钟，不足 {2 * size} 分钟用于紧邻环比（不跨午休）"
            )
            return result

        minutes = half[-2 * size : -size]
        prior = half[-2 * size - 1] if len(half) > 2 * size else None
        result["local_window"] = f"{minutes[0]}-{minutes[-1]}"
        price = _slice_price_metrics(self.rows, minutes, prior)
        if price:
            result["local_low"] = price["low"]
            result["local_range_pct"] = price["range_pct"]
            result["low_vs_local_low"] = round(current["low"] - price["low"], 6)
            if price["range_pct"] > 0:
                result["range_vs_local_ratio"] = round(current["range_pct"] / price["range_pct"], 4)

        stats = continuous_slice_stats(self.target, self.day, minutes)
        if "reason" in stats:
            result.update(local_label="待核实", local_reason=stats["reason"])
        else:
            ratio = round(current["volume_shares"] / stats["volume_shares"], 6)
            result.update(
                local_volume_shares=stats["volume_shares"],
                local_ratio=ratio,
                local_label=classify_volume_ratio(ratio),
            )
        return result

    def measure(
        self, minutes: list[str], prior: str | None, *, half: list[str] | None = None
    ) -> dict:
        """滚动窗额外提供同半场环比；分段缺口保留原有的精简结构。"""
        bounds = {"start_minute": minutes[0], "end_minute": minutes[-1]}
        if not self.target:
            return {"status": "unavailable", **bounds, "reason": "缺少标的分钟行情"}

        volume = continuous_slice_stats(self.target, self.day, minutes)
        price = _slice_price_metrics(self.rows, minutes, prior)
        rolling = half is not None
        if "reason" in volume or price is None:
            details = {**volume, **(price or {})} if rolling else {}
            reason = "窗口价格分钟不齐" if rolling else "时段价格分钟不齐"
            return {
                "status": "partial",
                **bounds,
                **details,
                "reason": volume.get("reason") or reason,
            }

        result = {"status": "ready", **bounds}
        if rolling:
            result["prior_minute"] = prior
        # 保留已冻结 v3 证据的字段顺序，文件 SHA-256 使用实际序列化字节。
        result.update(
            p0=price["p0"],
            p0_type=price["p0_type"],
            open=price["open"],
            high=price["high"],
            low=price["low"],
            close=price["close"],
            return_pct=price["return_pct"],
            trend=price["trend"],
            range_pct=price["range_pct"],
            close_position_pct=price["close_position_pct"],
            pullback_ratio_pct=price["pullback_ratio_pct"],
            lower_shadow_ratio_pct=price["lower_shadow_ratio_pct"],
            vwap=round(volume["vwap"], 6),
            volume_shares=volume["volume_shares"],
            amount_cny=volume["amount_cny"],
        )
        if half is not None:
            result.update(self._local_metrics(half, len(minutes), result))
        result.update(self._previous_metrics(minutes, prior, result, rolling=rolling))
        benchmark = _slice_price_metrics(self.benchmark, minutes, prior)
        result["comparison_return_pct"] = benchmark["return_pct"] if benchmark else None
        result["relative_strength_pp"] = (
            round(price["return_pct"] - benchmark["return_pct"], 6) if benchmark else None
        )
        return result


def compute_recent_windows(
    target: dict | None,
    comparison: dict | None,
    days: list[str],
    times: list[str],
    basis_changes: list[str] | None,
    *,
    windows: tuple[int, ...] = RECENT_WINDOW_MINUTES,
) -> dict:
    """计算当前连续半场内最近 5 / 15 / 30 / 60 分钟的量价与双基准量比。"""

    half_name = None
    half = []
    results = {}
    if times:
        morning = times[-1] <= "11:30"
        half_name = "morning" if morning else "afternoon"
        half = [m for m in times if (m <= "11:30" if morning else m >= "13:01")]
        metrics = _WindowMetrics(target, comparison, days, basis_changes)
        for size in windows:
            key = f"{size}m"
            item = {"window_minutes": size, "half_session": half_name}
            if len(half) < size:
                results[key] = {
                    "status": "insufficient_minutes",
                    **item,
                    "available_minutes": len(half),
                    "reason": f"当前连续半场仅 {len(half)} 分钟，不足 {size} 分钟（不跨午休拼接）",
                }
                continue
            prior = half[-size - 1] if len(half) > size else None
            measured = metrics.measure(half[-size:], prior, half=half)
            results[key] = {"status": measured["status"], **item, **measured}
    return {
        "definition": "当前连续半场末段滚动窗口（不跨午休拼接）",
        "primary_window": "15m",
        "impulse_window": "5m",
        "thresholds": dict(VOLUME_RATIO_THRESHOLDS),
        "threshold_note": "试行参考区间，未做历史回测；分析时须与具体量比和双基准并列呈现",
        "half_session": half_name,
        "available_half_minutes": len(half),
        "windows": results,
    }


def compute_session_breakdown(
    target: dict | None,
    comparison: dict | None,
    days: list[str],
    times: list[str],
    basis_changes: list[str] | None,
) -> dict:
    """计算全天连续竞价及上午／午后分段的客观量价指标，供盘后复盘使用。"""

    metrics = _WindowMetrics(target, comparison, days, basis_changes)
    morning = [m for m in times if m <= "11:30"]
    afternoon = [m for m in times if m >= "13:01"]
    # 午后整段以午收为基准，滚动窗口则不借用午休前的分钟。
    segments = {}
    for key, minutes, prior in (
        ("full_day", times, None),
        ("morning", morning, None),
        ("afternoon", afternoon, morning[-1] if morning else None),
    ):
        segments[key] = (
            metrics.measure(minutes, prior)
            if minutes
            else {"status": "unavailable", "reason": "该时段无连续竞价分钟"}
        )
    return {
        "definition": "全天连续竞价及上午／午后分段指标（不含盘后固定价格交易）",
        "thresholds": dict(VOLUME_RATIO_THRESHOLDS),
        "segments": segments,
    }


def aligned_prices(
    target: dict | None, comparison: dict | None, day: str, times: list[str]
) -> list[dict]:
    if not target or not comparison:
        return []
    rows = target["sessions"][day]
    peer = comparison["prices"]
    if times[0] not in rows or times[0] not in peer:
        return []
    base, peer_base = rows[times[0]].get("open"), peer[times[0]].get("open")
    if base is None or peer_base is None or base <= 0 or peer_base <= 0:
        return []
    return [
        {
            "minute_end": t,
            "etf": rows[t]["close"],
            "comparison": peer[t]["close"],
            "etf_return_pct": round(100 * (rows[t]["close"] / base - 1), 6),
            "comparison_return_pct": round(100 * (peer[t]["close"] / peer_base - 1), 6),
        }
        for t in times
        if t in rows and t in peer
    ]
