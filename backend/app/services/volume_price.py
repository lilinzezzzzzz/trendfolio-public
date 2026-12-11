"""按次冻结一个 ETF、一个连续竞价观察窗口的量价证据。"""

import asyncio
import hashlib
import json
import re
import tomllib
from datetime import date, datetime, time, timedelta
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4

import httpx

from app.config import PROJECT_ROOT, SHANGHAI, Settings
from app.infrastructure.files import FileStorage
from app.infrastructure.minute_cache import content_hash
from app.providers.volume_price import MinuteSources
from app.providers.volume_price_supplemental import SupplementalSources
from app.services.workflow import WorkflowService

RULES = PROJECT_ROOT / "strategies/analysis/volume-price"
FORMAT = "minute-collection-v2"
RECENT_WINDOW_MINUTES = (5, 15, 30)
PRICE_TREND_FLAT_THRESHOLD_PCT = 0.15
VOLUME_RATIO_THRESHOLDS = {
    "heavy_shrink_max": 0.55,
    "shrink_max": 0.70,
    "expand_min": 1.30,
    "heavy_expand_min": 1.80,
}


def classify_price_trend(return_pct: float | None) -> str:
    """按窗口净涨跌幅分类客观方向标签（上涨 / 下跌 / 震荡横盘）。"""
    if return_pct is None:
        return "待核实"
    if return_pct > PRICE_TREND_FLAT_THRESHOLD_PCT:
        return "上涨"
    if return_pct < -PRICE_TREND_FLAT_THRESHOLD_PCT:
        return "下跌"
    return "震荡横盘"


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


def window_minutes(
    day: date, slot: str, cutoff: str | None, now: datetime, symbol: str
) -> tuple[datetime, list[str]]:
    # 沪市基金在 2026-07-06 之前下午连续竞价至 15:00。
    last = time(15) if symbol.startswith("5") and day < date(2026, 7, 6) else time(14, 57)
    if slot == "intraday":
        if cutoff is None and day == now.date():
            end = min(time(now.hour, now.minute), last)
            if time(11, 30) < end <= time(13):
                end = time(11, 30)
        elif cutoff and re.fullmatch(r"[0-2]\d:[0-5]\d", cutoff):
            end = time.fromisoformat(cutoff)
        else:
            raise ValueError("历史盘中窗口须指定北京时间 --cutoff HH:MM")
    else:
        if cutoff:
            raise ValueError("午间及日终截止时间由时段确定")
        end = time(11, 30) if slot == "midday" else time(15)
    stamp = datetime.combine(day, end, SHANGHAI)
    if stamp > now:
        raise ValueError("目标窗口尚未结束")
    if slot == "intraday" and not (time(9, 30) < end <= time(11, 30) or time(13) < end <= last):
        raise ValueError("盘中截止须为连续竞价分钟结束时点")
    times = []
    for start, stop in [(time(9, 30), time(11, 30)), (time(13), last)]:
        cursor = datetime.combine(day, start)
        while cursor.time() < min(end, stop):
            cursor += timedelta(minutes=1)
            times.append(cursor.strftime("%H:%M"))
    return stamp, times


def collection_profile(path: Path) -> tuple[dict, str]:
    if not path.is_file():
        return {}, ""
    text = path.read_text()
    match = re.search(r"^```toml\n(.*?)^```\s*$", text, re.M | re.S)
    if not match:
        return {}, text
    return tomllib.loads(match[1]), text


async def select_context(
    workflow: WorkflowService, symbol: str, cutoff: datetime, version: str | None
) -> dict:
    if version:
        context = workflow.context_bundle(version)
        if context.get("context_version") != version:
            raise ValueError("冻结文件中的上下文版本与指定版本不一致")
        return context
    # 回看已过去的窗口，选目标截止前、日线已覆盖上一交易日的最近冻结版本。
    if datetime.now(SHANGHAI) >= cutoff + timedelta(minutes=1):
        candidates = []
        day = cutoff.date().isoformat()
        for path in (workflow.storage_directory() / "contexts").glob("*.json"):
            item = json.loads(path.read_bytes())
            created = datetime.fromisoformat(item["generated_at"])
            if created > cutoff:
                continue
            sessions = (item.get("calendar") or {}).get("sessions", [])
            if day not in sessions or sessions.index(day) == 0:
                continue
            previous = sessions[sessions.index(day) - 1]
            materials = item.get("material_inventory", {}).get("materials", [])
            if any(
                m["symbol"] == symbol
                and m["state"] == "reusable"
                and m["raw"]["last_date"] == m["qfq"]["last_date"] == previous
                for m in materials
            ):
                candidates.append((created, path.stem))
        if candidates:
            selected = max(candidates)[1]
            context = workflow.context_bundle(selected)
            if context.get("context_version") != selected:
                raise ValueError("目标时点冻结文件版本不匹配")
            return context
    return await workflow.prepare_context(symbols=[symbol])


def etf_secid(symbol: str) -> str:
    if not re.fullmatch(r"[15][0-9]{5}", symbol):
        raise ValueError("仅支持沪深上市 ETF 的六位代码")
    return f"{int(symbol.startswith('5'))}.{symbol}"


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
        if basis_changes is None:
            prior_window["reason"] = "标的资料未登记份额变更口径"
        elif any(previous < event <= target for event in basis_changes):
            prior_window["reason"] = "与上一交易日跨份额变更，成交量口径待核实"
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
        opening = rows[times[0]].get("open")
        if opening is None or opening <= 0:
            windows[day] = {"missing": [], "reason": "首分钟开盘价缺失"}
            continue
        close = rows[times[-1]]["close"]
        high = max(rows[minute]["high"] for minute in times)
        low = min(rows[minute]["low"] for minute in times)
        span = high - low
        return_pct = round(100 * (close - opening) / opening, 6)
        windows[day] = {
            "open": opening,
            "close": close,
            "high": high,
            "low": low,
            "return_pct": return_pct,
            "trend": classify_price_trend(return_pct),
            "range_pct": round(100 * (high - low) / opening, 6),
            "close_position_pct": round(100 * (close - low) / span, 2) if span > 0 else None,
            "pullback_ratio_pct": round(100 * (high - close) / span, 2) if span > 0 else None,
            "lower_shadow_ratio_pct": (
                round(100 * (min(opening, close) - low) / span, 2) if span > 0 else None
            ),
        }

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


def _continuous_slice_stats(data: dict, day: str, slice_minutes: list[str]) -> dict:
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


def _slice_price_metrics(
    rows: dict, slice_minutes: list[str], prior_minute: str | None
) -> dict | None:
    if any(minute not in rows for minute in slice_minutes):
        return None
    start_m, end_m = slice_minutes[0], slice_minutes[-1]
    p0: float | None = None
    p0_type = "window_open"
    if prior_minute is not None and prior_minute in rows:
        prior_close = rows[prior_minute].get("close")
        if prior_close is not None and prior_close > 0:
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


def compute_recent_windows(
    target: dict | None,
    comparison: dict | None,
    days: list[str],
    times: list[str],
    basis_changes: list[str] | None,
    *,
    windows: tuple[int, ...] = RECENT_WINDOW_MINUTES,
) -> dict:
    """计算当前连续半场内最近 N 分钟窗口（默认 5m / 15m / 30m）的量价与双基准量比。"""
    if not times:
        return {
            "definition": "当前连续半场末段滚动窗口（不跨午休拼接）",
            "primary_window": "15m",
            "impulse_window": "5m",
            "thresholds": dict(VOLUME_RATIO_THRESHOLDS),
            "threshold_note": "试行参考区间，未做历史回测；分析时须与具体量比和双基准并列呈现",
            "half_session": None,
            "available_half_minutes": 0,
            "windows": {},
        }
    end_minute = times[-1]
    is_morning = end_minute <= "11:30"
    half = [m for m in times if (m <= "11:30" if is_morning else m >= "13:01")]
    half_name = "morning" if is_morning else "afternoon"
    target_day = days[-1]
    previous_day = days[-2] if len(days) > 1 else None
    target_rows = target["sessions"].get(target_day, {}) if target else {}
    previous_rows = target["sessions"].get(previous_day, {}) if target and previous_day else {}
    comp_prices = comparison["prices"] if comparison else {}

    basis_gap: str | None = None
    if previous_day is None:
        basis_gap = "缺少上一交易日"
    elif basis_changes is None:
        basis_gap = "标的资料未登记份额变更口径"
    elif any(previous_day < event <= target_day for event in basis_changes):
        basis_gap = "与上一交易日跨份额变更，成交量口径待核实"

    window_results: dict[str, dict] = {}
    for size in windows:
        key = f"{size}m"
        if len(half) < size:
            window_results[key] = {
                "status": "insufficient_minutes",
                "window_minutes": size,
                "half_session": half_name,
                "available_minutes": len(half),
                "reason": f"当前连续半场仅 {len(half)} 分钟，不足 {size} 分钟（不跨午休拼接）",
            }
            continue
        win = half[-size:]
        start_m, end_m = win[0], win[-1]
        prior_m = half[-size - 1] if len(half) > size else None
        if not target:
            window_results[key] = {
                "status": "unavailable",
                "window_minutes": size,
                "half_session": half_name,
                "start_minute": start_m,
                "end_minute": end_m,
                "reason": "缺少标的分钟行情",
            }
            continue

        cur_vol = _continuous_slice_stats(target, target_day, win)
        cur_price = _slice_price_metrics(target_rows, win, prior_m)
        if "reason" in cur_vol or cur_price is None:
            window_results[key] = {
                "status": "partial",
                "window_minutes": size,
                "half_session": half_name,
                "start_minute": start_m,
                "end_minute": end_m,
                "reason": cur_vol.get("reason") or "窗口价格分钟不齐",
            }
            continue

        local_window: str | None = None
        local_volume_shares: float | int | None = None
        local_ratio: float | None = None
        local_label = "不适用"
        local_reason: str | None = None
        local_low: float | None = None
        local_range_pct: float | None = None
        low_vs_local_low: float | None = None
        range_vs_local_ratio: float | None = None
        if len(half) >= 2 * size:
            local_slice = half[-2 * size : -size]
            local_window = f"{local_slice[0]}-{local_slice[-1]}"
            local_prior = half[-2 * size - 1] if len(half) > 2 * size else None
            local_price = _slice_price_metrics(target_rows, local_slice, local_prior)
            if local_price is not None:
                local_low = local_price["low"]
                local_range_pct = local_price["range_pct"]
                low_vs_local_low = round(cur_price["low"] - local_low, 6)
                if local_range_pct > 0:
                    range_vs_local_ratio = round(cur_price["range_pct"] / local_range_pct, 4)
            local_stats = _continuous_slice_stats(target, target_day, local_slice)
            if "reason" not in local_stats:
                local_volume_shares = local_stats["volume_shares"]
                local_ratio = round(cur_vol["volume_shares"] / local_volume_shares, 6)
                local_label = classify_volume_ratio(local_ratio)
            else:
                local_label = "待核实"
                local_reason = local_stats["reason"]
        else:
            local_reason = (
                f"当前连续半场仅 {len(half)} 分钟，不足 {2 * size} 分钟用于紧邻环比（不跨午休）"
            )

        prev_volume_shares: float | int | None = None
        prev_ratio: float | None = None
        prev_label = "待核实"
        prev_reason = basis_gap
        prev_return_pct: float | None = None
        prev_range_pct: float | None = None
        return_delta_pp: float | None = None
        range_delta_pp: float | None = None
        if previous_day is not None:
            if prev_reason is None:
                prev_stats = _continuous_slice_stats(target, previous_day, win)
                if "reason" not in prev_stats:
                    prev_volume_shares = prev_stats["volume_shares"]
                    prev_ratio = round(cur_vol["volume_shares"] / prev_volume_shares, 6)
                    prev_label = classify_volume_ratio(prev_ratio)
                else:
                    prev_reason = prev_stats["reason"]
            prev_price = _slice_price_metrics(previous_rows, win, prior_m)
            if prev_price is not None:
                prev_return_pct = prev_price["return_pct"]
                prev_range_pct = prev_price["range_pct"]
                return_delta_pp = round(cur_price["return_pct"] - prev_return_pct, 6)
                range_delta_pp = round(cur_price["range_pct"] - prev_range_pct, 6)

        comp_return_pct: float | None = None
        relative_strength_pp: float | None = None
        if comp_prices:
            comp_price = _slice_price_metrics(comp_prices, win, prior_m)
            if comp_price is not None:
                comp_return_pct = comp_price["return_pct"]
                relative_strength_pp = round(cur_price["return_pct"] - comp_return_pct, 6)

        window_results[key] = {
            "status": "ready",
            "window_minutes": size,
            "half_session": half_name,
            "start_minute": start_m,
            "end_minute": end_m,
            "prior_minute": prior_m,
            "p0": cur_price["p0"],
            "p0_type": cur_price["p0_type"],
            "open": cur_price["open"],
            "high": cur_price["high"],
            "low": cur_price["low"],
            "close": cur_price["close"],
            "return_pct": cur_price["return_pct"],
            "trend": cur_price["trend"],
            "range_pct": cur_price["range_pct"],
            "close_position_pct": cur_price["close_position_pct"],
            "pullback_ratio_pct": cur_price["pullback_ratio_pct"],
            "lower_shadow_ratio_pct": cur_price["lower_shadow_ratio_pct"],
            "vwap": round(cur_vol["vwap"], 6),
            "volume_shares": cur_vol["volume_shares"],
            "amount_cny": cur_vol["amount_cny"],
            "local_window": local_window,
            "local_volume_shares": local_volume_shares,
            "local_ratio": local_ratio,
            "local_label": local_label,
            "local_reason": local_reason,
            "local_low": local_low,
            "local_range_pct": local_range_pct,
            "low_vs_local_low": low_vs_local_low,
            "range_vs_local_ratio": range_vs_local_ratio,
            "previous_session": previous_day,
            "previous_session_volume_shares": prev_volume_shares,
            "previous_session_ratio": prev_ratio,
            "previous_session_label": prev_label,
            "previous_session_reason": prev_reason,
            "previous_session_return_pct": prev_return_pct,
            "previous_session_range_pct": prev_range_pct,
            "return_delta_pp": return_delta_pp,
            "range_delta_pp": range_delta_pp,
            "comparison_return_pct": comp_return_pct,
            "relative_strength_pp": relative_strength_pp,
        }

    return {
        "definition": "当前连续半场末段滚动窗口（不跨午休拼接）",
        "primary_window": "15m",
        "impulse_window": "5m",
        "thresholds": dict(VOLUME_RATIO_THRESHOLDS),
        "threshold_note": "试行参考区间，未做历史回测；分析时须与具体量比和双基准并列呈现",
        "half_session": half_name,
        "available_half_minutes": len(half),
        "windows": window_results,
    }


def compute_session_breakdown(
    target: dict | None,
    comparison: dict | None,
    days: list[str],
    times: list[str],
    basis_changes: list[str] | None,
) -> dict:
    """计算全天连续竞价及上午／午后分段的客观量价指标，供盘后复盘使用。"""
    target_day = days[-1]
    previous_day = days[-2] if len(days) > 1 else None
    target_rows = target["sessions"].get(target_day, {}) if target else {}
    previous_rows = target["sessions"].get(previous_day, {}) if target and previous_day else {}
    comp_prices = comparison["prices"] if comparison else {}

    basis_gap: str | None = None
    if previous_day is None:
        basis_gap = "缺少上一交易日"
    elif basis_changes is None:
        basis_gap = "标的资料未登记份额变更口径"
    elif any(previous_day < event <= target_day for event in basis_changes):
        basis_gap = "与上一交易日跨份额变更，成交量口径待核实"

    morning = [m for m in times if m <= "11:30"]
    afternoon = [m for m in times if m >= "13:01"]
    slices: list[tuple[str, list[str], str | None]] = [
        ("full_day", list(times), None),
        ("morning", morning, None),
        ("afternoon", afternoon, morning[-1] if morning else None),
    ]
    segments: dict[str, dict] = {}
    for key, seg_minutes, prior_m in slices:
        if not seg_minutes:
            segments[key] = {"status": "unavailable", "reason": "该时段无连续竞价分钟"}
            continue
        start_m, end_m = seg_minutes[0], seg_minutes[-1]
        if not target:
            segments[key] = {
                "status": "unavailable",
                "start_minute": start_m,
                "end_minute": end_m,
                "reason": "缺少标的分钟行情",
            }
            continue
        cur_vol = _continuous_slice_stats(target, target_day, seg_minutes)
        cur_price = _slice_price_metrics(target_rows, seg_minutes, prior_m)
        if "reason" in cur_vol or cur_price is None:
            segments[key] = {
                "status": "partial",
                "start_minute": start_m,
                "end_minute": end_m,
                "reason": cur_vol.get("reason") or "时段价格分钟不齐",
            }
            continue

        prev_volume_shares: float | int | None = None
        prev_ratio: float | None = None
        prev_label = "待核实"
        prev_reason = basis_gap
        prev_return_pct: float | None = None
        if previous_day is not None:
            if prev_reason is None:
                prev_stats = _continuous_slice_stats(target, previous_day, seg_minutes)
                if "reason" not in prev_stats:
                    prev_volume_shares = prev_stats["volume_shares"]
                    prev_ratio = round(cur_vol["volume_shares"] / prev_volume_shares, 6)
                    prev_label = classify_volume_ratio(prev_ratio)
                else:
                    prev_reason = prev_stats["reason"]
            prev_price = _slice_price_metrics(previous_rows, seg_minutes, prior_m)
            if prev_price is not None:
                prev_return_pct = prev_price["return_pct"]

        comp_return_pct: float | None = None
        relative_strength_pp: float | None = None
        if comp_prices:
            comp_price = _slice_price_metrics(comp_prices, seg_minutes, prior_m)
            if comp_price is not None:
                comp_return_pct = comp_price["return_pct"]
                relative_strength_pp = round(cur_price["return_pct"] - comp_return_pct, 6)

        segments[key] = {
            "status": "ready",
            "start_minute": start_m,
            "end_minute": end_m,
            "p0": cur_price["p0"],
            "p0_type": cur_price["p0_type"],
            "open": cur_price["open"],
            "high": cur_price["high"],
            "low": cur_price["low"],
            "close": cur_price["close"],
            "return_pct": cur_price["return_pct"],
            "trend": cur_price["trend"],
            "range_pct": cur_price["range_pct"],
            "close_position_pct": cur_price["close_position_pct"],
            "pullback_ratio_pct": cur_price["pullback_ratio_pct"],
            "lower_shadow_ratio_pct": cur_price["lower_shadow_ratio_pct"],
            "vwap": round(cur_vol["vwap"], 6),
            "volume_shares": cur_vol["volume_shares"],
            "amount_cny": cur_vol["amount_cny"],
            "previous_session": previous_day,
            "previous_session_volume_shares": prev_volume_shares,
            "previous_session_ratio": prev_ratio,
            "previous_session_label": prev_label,
            "previous_session_reason": prev_reason,
            "previous_session_return_pct": prev_return_pct,
            "comparison_return_pct": comp_return_pct,
            "relative_strength_pp": relative_strength_pp,
        }
    return {
        "definition": "全天连续竞价及上午／午后分段指标（不含盘后固定价格交易）",
        "thresholds": dict(VOLUME_RATIO_THRESHOLDS),
        "segments": segments,
    }


def _has_opening_prices(data: dict, days: list[str], first_minute: str) -> bool:
    for day in days:
        row = data["sessions"].get(day, {}).get(first_minute)
        if not row or row.get("open") is None or row["open"] <= 0:
            return False
    return True


async def target_minutes(
    sources: MinuteSources,
    symbol: str,
    days: list[str],
    times: list[str],
    basis_changes: list[str] | None,
    observation: list[str],
) -> tuple[dict | None, dict | None, list[str]]:
    errors = []
    candidates = []
    deferred_open_gap: str | None = None
    for provider in ("tdx", "eastmoney"):
        try:
            if provider == "eastmoney":
                data = await sources.eastmoney(etf_secid(symbol), days, observation, trends=True)
            else:
                data = await sources.tdx(symbol, days, observation)
            summary = summarize(data, days, times, basis_changes)
            candidates.append((data, summary))
            if (
                summary["relative_volume"] is not None
                and observation[-1] in data["sessions"][days[-1]]
            ):
                if _has_opening_prices(data, days, times[0]):
                    return data, summary, errors
                deferred_open_gap = f"{provider}：历史日首分钟开盘价缺失（保留同源量比与当日价格）"
                continue
            errors.append(f"{provider}：完整同源窗口不足")
        except (OSError, httpx.HTTPError, RuntimeError, ValueError) as exc:
            errors.append(f"{provider}：{exc}")
    if deferred_open_gap:
        errors.append(deferred_open_gap)
    if not any(all(t in data["sessions"][days[-1]] for t in observation) for data, _ in candidates):
        try:
            data = await sources.eastmoney(etf_secid(symbol), days, observation, trends=False)
            # kline 的首分钟可能合并竞价，单独保留 OHLC，量比留待核实。
            data["auctions"] = {}
            candidates.append((data, summarize(data, days, times, basis_changes)))
        except (OSError, httpx.HTTPError, RuntimeError, ValueError) as exc:
            errors.append(f"东财分钟 K 线：{exc}")
    if not candidates:
        return None, None, errors
    data, summary = max(
        candidates,
        key=lambda pair: (
            "reason" not in pair[1]["windows"][days[-1]],
            _has_opening_prices(pair[0], days, times[0]),
            len(pair[0]["sessions"].get(days[-1], {})),
            pair[1]["previous_volume_shares"] is not None,
        ),
    )
    return data, summary, errors


def _validate_benchmark_rows(rows: dict, times: list[str]) -> dict[str, dict[str, float]]:
    missing = [minute for minute in times if minute not in rows]
    if missing:
        raise ValueError(f"对照分钟覆盖不完整，缺 {len(missing)} 分钟，首个缺口 {missing[0]}")
    opening = rows[times[0]].get("open")
    if opening is None or opening <= 0:
        raise ValueError("对照首分钟开盘价缺失")
    # 对照指数与 ETF 的量额单位可不同。只保留核实的对照价格。
    return {t: {k: rows[t][k] for k in ("open", "close", "high", "low")} for t in times}


async def benchmark_minutes(
    sources: MinuteSources, index: str | None, peers: list[str], day: str, times: list[str]
) -> tuple[dict | None, list[str]]:
    errors = [] if index else ["缺少已核实的指数行情映射"]
    for secid in ([index] if index else []) + peers:
        try:
            data = await sources.eastmoney(secid, [day], times, trends=False)
            prices = _validate_benchmark_rows(data["sessions"][day], times)
            return {
                "kind": "index" if secid == index else "peer_etf",
                "secid": secid,
                "source": data["source"],
                "fetched_at": data["fetched_at"],
                "prices": prices,
            }, errors
        except (OSError, httpx.HTTPError, RuntimeError, ValueError) as primary_exc:
            try:
                fallback = await sources.eastmoney(secid, [day], times, trends=True)
                prices = _validate_benchmark_rows(fallback["sessions"][day], times)
                errors.append(
                    f"{secid}：push2 kline 失败（{primary_exc}），已降级至 push2his trends2"
                )
                return {
                    "kind": "index" if secid == index else "peer_etf",
                    "secid": secid,
                    "source": fallback["source"],
                    "fallback_from": "push2_kline",
                    "fetched_at": fallback["fetched_at"],
                    "prices": prices,
                }, errors
            except (OSError, httpx.HTTPError, RuntimeError, ValueError) as fallback_exc:
                if str(fallback_exc) == str(primary_exc):
                    errors.append(f"{secid}：{primary_exc}")
                else:
                    errors.append(
                        f"{secid}：push2 kline（{primary_exc}）；push2his trends2（{fallback_exc}）"
                    )
    return None, errors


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


def _evidence_path(records: Path, slot: str, identifier: str) -> Path:
    """返回指定时段的量价证据落盘路径；盘后复盘按标的与交易日固定复用单目录。"""
    if slot == "close":
        return records / "close" / "evidence.json"
    return records / identifier / "evidence.json"


def _previous_full_day_volume(
    context: dict,
    symbol: str,
    previous_day: str | None,
    target_day: str,
    basis_changes: list[str] | None,
    *,
    storage_root: Path,
) -> float | None:
    """从冻结日线证据读取上一交易日常规时段全天成交量（统一为份），不可比或缺失时返回 None。"""
    if previous_day is None or basis_changes is None:
        return None
    if any(previous_day < event <= target_day for event in basis_changes):
        return None
    evidence_path = context.get("market_evidence_file")
    if not isinstance(evidence_path, str) or not evidence_path:
        return None
    try:
        resolved_root = storage_root.resolve()
        path = Path(evidence_path).resolve()
    except OSError:
        return None
    if not path.is_relative_to(resolved_root) or not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text())
    except OSError, ValueError:
        return None
    raw_bars = ((payload.get("daily_evidence") or {}).get(symbol) or {}).get("raw") or []
    for bar in raw_bars:
        if not isinstance(bar, dict) or bar.get("trade_date") != previous_day:
            continue
        source = str(bar.get("source") or "").lower()
        try:
            raw_vol = float(bar["volume"])
        except KeyError, TypeError, ValueError:
            return None
        if raw_vol <= 0:
            return None
        if source.startswith("tdx"):
            return raw_vol
        if source.startswith(("eastmoney", "akshare")):
            return raw_vol * 100.0
        return None
    return None


async def collect_window(
    settings: Settings,
    context: dict,
    symbol: str,
    day: date,
    slot: str,
    cutoff: str | None,
    refresh: bool = False,
    *,
    now: datetime | None = None,
) -> dict:
    started = perf_counter()
    now = now or datetime.now(SHANGHAI)
    etf_secid(symbol)
    if symbol not in {x["symbol"] for x in context["research_targets"]}:
        raise ValueError("标的不在所绑定上下文的观察列表")
    stamp, times = window_minutes(day, slot, cutoff, now, symbol)
    observation = [*times, "15:00"] if slot == "close" and times[-1] != "15:00" else times
    sessions = (context.get("calendar") or {}).get("sessions", [])
    target_day = day.isoformat()
    if target_day not in sessions:
        raise ValueError("目标日不在冻结交易日历中")
    pos = sessions.index(target_day)
    days = sessions[max(0, pos - 1) : pos + 1]
    profile, instrument_rule = collection_profile(RULES / "instruments" / f"{symbol}.md")
    index_code = profile.get("index_code")
    allow_peer_fallback = profile.get("allow_peer_fallback", True)
    if not isinstance(allow_peer_fallback, bool):
        raise ValueError("标的资料的 allow_peer_fallback 须为布尔值")
    index, peers = None, []
    rules = {}
    if instrument_rule:
        rules[f"instruments/{symbol}.md"] = instrument_rule
    if index_code is not None:
        if not isinstance(index_code, str) or not re.fullmatch(r"[0-9]{6}", index_code):
            raise ValueError("标的资料中的指数代码无效")
        sector, index_rule = collection_profile(RULES / "sectors" / f"{index_code}.md")
        if index_rule:
            rules[f"sectors/{index_code}.md"] = index_rule
        index = sector.get("eastmoney_secid")
        if index is not None and (
            not isinstance(index, str) or not re.fullmatch(r"[0-9]+\." + index_code, index)
        ):
            raise ValueError("指数行情标识与标的映射不一致")
        if allow_peer_fallback:
            peers = [etf_secid(s) for s in sector.get("peer_etfs", []) if s != symbol]
    changes = profile.get("share_basis_changes")
    if changes is not None:
        changes = [date.fromisoformat(s).isoformat() for s in changes]
    slot_spec = "post-close.md" if slot == "close" else "intraday.md"
    rule_names = [
        "README.md",
        "market-data.md",
        slot_spec,
        "templates/output.md",
        f"templates/{slot}.md",
    ]
    for name in rule_names:
        rules[name] = (RULES / name).read_text()
    hashes = {n: hashlib.sha256(t.encode()).hexdigest() for n, t in rules.items()}
    binding = dict(
        format=FORMAT,
        symbol=symbol,
        trade_date=target_day,
        slot=slot,
        cutoff=stamp.isoformat(),
        history_days=days[:-1],
        rule_revisions=hashes,
        context_version=context["context_version"],
        provider_settings_digest=content_hash(
            settings.research.data.sources.model_dump(mode="json")
        ),
    )
    key = content_hash(binding)
    directory = settings.research.storage_path()
    storage = FileStorage(directory, settings.research.storage)
    cache = directory / "volume-price-cache"
    records = directory.parent / "volume-price" / symbol / target_day
    # All file components above are validated codes, dates or fixed names.
    if not cache.resolve().is_relative_to(directory) or not records.resolve().is_relative_to(
        directory.parent
    ):
        raise ValueError("量价证据或缓存路径超出配置的研究目录")
    index_path = cache / f"{key}.json"
    async with storage.lock(cache / f"{key}.lock"):
        if not refresh and index_path.is_file():
            pointer = storage.read_json(index_path)
            identifier = str(UUID(pointer["request_id"]))
            path = _evidence_path(records, slot, identifier)
            if path.is_file():
                evidence = storage.read_json(path)
                if slot == "close" and (
                    evidence.get("binding") != binding or evidence.get("request_id") != identifier
                ):
                    pass
                else:
                    if (
                        content_hash(evidence) != pointer["sha256"]
                        or evidence["binding"] != binding
                        or evidence["request_id"] != identifier
                    ):
                        raise ValueError("量价冻结文件校验失败")
                    return receipt(evidence, path, True, {}, started)

        timeout = settings.research.data.sources.eastmoney.timeout_seconds
        async with httpx.AsyncClient(
            timeout=timeout,
            headers={"Referer": "https://quote.eastmoney.com/", "User-Agent": "Mozilla/5.0"},
        ) as client:
            sources = MinuteSources(settings.research.data, client, storage, refresh=refresh)
            (target, summary, issues), (comparison, comparison_issues) = await asyncio.gather(
                target_minutes(sources, symbol, days, times, changes, observation),
                benchmark_minutes(sources, index, peers, target_day, observation),
            )
        aligned = aligned_prices(target, comparison, target_day, observation)
        price_comparison = compare_prices_since_open(target, days, times) if target else None
        recent_windows = compute_recent_windows(target, comparison, days, times, changes)
        session_breakdown = (
            compute_session_breakdown(target, comparison, days, times, changes)
            if slot == "close"
            else None
        )
        previous_day = days[-2] if len(days) >= 2 else None
        if summary is not None:
            prev_full_vol = _previous_full_day_volume(
                context, symbol, previous_day, target_day, changes, storage_root=directory
            )
            today_win = summary.get("windows", {}).get(target_day) or {}
            today_vol = today_win.get("volume_shares") if "reason" not in today_win else None
            summary["previous_full_day_volume_shares"] = prev_full_vol
            summary["vs_previous_full_day_pct"] = (
                round(100.0 * today_vol / prev_full_vol, 2)
                if prev_full_vol is not None and prev_full_vol > 0 and today_vol is not None
                else None
            )
        prices_ready = bool(
            price_comparison
            and all("reason" not in window for window in price_comparison["windows"].values())
        )
        ready = bool(
            summary
            and summary["relative_volume"] is not None
            and len(aligned) == len(observation)
            and prices_ready
        )
        evidence = {
            "request_id": str(uuid4()),
            "binding": binding,
            "market_evidence_file": context["market_evidence_file"],
            "generated_at": datetime.now(SHANGHAI).isoformat(),
            "timezone": "Asia/Shanghai",
            "evidence_mode": "事后重建"
            if now.date() > day or now > stamp + timedelta(minutes=1)
            else "当时采集",
            "scope": "未复权分钟线及连续竞价涨跌、振幅、量比和 VWAP。成交量为份，成交额为元。",
            "expected_minutes": observation,
            "continuous_minutes": times,
            "source_attempts": dict(sources.requests),
            "target": target,
            "volume_comparison": summary,
            "price_comparison": price_comparison,
            "recent_windows": recent_windows,
            "session_breakdown": session_breakdown,
            "comparison_policy": {
                "index_secid": index,
                "allow_peer_fallback": allow_peer_fallback,
            },
            "comparison": comparison,
            "aligned": aligned,
            "return_basis": "各自首个完整分钟开盘价",
            "data_gate": {
                "status": "ready" if ready else "partial",
                "scope": "分钟采集、同源量比和同窗对齐",
                "calendar_source": context["calendar"].get("source"),
                "bound_context_generated_at": context.get("generated_at"),
                "previous_session": days[-2] if len(days) >= 2 else None,
                "adjustment": "raw",
                "target_gaps": issues,
                "comparison_gaps": comparison_issues,
            },
            "rules": rules,
        }
        path = _evidence_path(records, slot, evidence["request_id"])
        path.parent.mkdir(parents=True, exist_ok=(slot == "close"))
        storage.write_json(path, evidence)
        if ready:
            storage.write_json(
                index_path, {"request_id": evidence["request_id"], "sha256": content_hash(evidence)}
            )
        return receipt(evidence, path, False, sources.requests, started)


def receipt(evidence, path, cached, requests, started):
    day = evidence["binding"]["trade_date"]
    summary = evidence["volume_comparison"] or {}
    previous = evidence["data_gate"]["previous_session"]
    target = evidence["target"]
    rows = target["sessions"][day] if target else {}
    comparison = evidence["comparison"]
    return {
        "evidence_file": str(path),
        "request_id": evidence["request_id"],
        "evidence_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "context_version": evidence["binding"]["context_version"],
        "cutoff": evidence["binding"]["cutoff"],
        "status": evidence["data_gate"]["status"],
        "data_gate": evidence["data_gate"],
        "cache_hit": cached,
        "request_counts": dict(requests),
        "external_requests": sum(v for k, v in requests.items() if k != "tdx_connect"),
        "collection_seconds": round(perf_counter() - started, 4),
        "results": {
            "source": target["source"] if target else None,
            "minutes": len(rows),
            "last_available_minute": max(rows) if rows else None,
            "close": rows.get(evidence["expected_minutes"][-1], {}).get("close"),
            "target_window": summary.get("windows", {}).get(day),
            "previous_session": previous,
            "previous_window": summary.get("windows", {}).get(previous),
            "previous_volume_shares": summary.get("previous_volume_shares"),
            "relative_volume": summary.get("relative_volume"),
            "relative_volume_label": summary.get("relative_volume_label"),
            "previous_full_day_volume_shares": summary.get("previous_full_day_volume_shares"),
            "vs_previous_full_day_pct": summary.get("vs_previous_full_day_pct"),
            "price_comparison": evidence.get("price_comparison"),
            "recent_windows": evidence.get("recent_windows"),
            "session_breakdown": evidence.get("session_breakdown"),
            "comparison": comparison["secid"] if comparison else None,
            "comparison_kind": comparison["kind"] if comparison else None,
            "aligned_minutes": len(evidence["aligned"]),
            "aligned_last": evidence["aligned"][-1] if evidence["aligned"] else None,
        },
    }


SUPPLEMENTAL_SECTIONS = (
    "tdx_ticks",
    "order_flow_intraday",
    "order_flow_daily",
    "quote_snapshot",
    "exchange_disclosures",
)


def _apply_quote_snapshot_gate(
    snapshot: dict,
    *,
    trade_date: str,
    slot: str,
    cutoff_iso: str,
    tolerance_seconds: int = 120,
) -> tuple[dict, str | None]:
    parsed = snapshot.get("parsed") if isinstance(snapshot, dict) else None
    quote_time = str((parsed or {}).get("quote_time") or "").strip()
    if not re.fullmatch(r"\d{14}", quote_time):
        reason = f"quote_snapshot：报价时间戳缺失或格式无效（{quote_time or '空'}）"
        return {
            "status": "after_cutoff",
            "source": snapshot.get("source"),
            "fetched_at": snapshot.get("fetched_at"),
            "quote_time": quote_time or None,
            "cutoff": cutoff_iso,
            "reason": reason,
        }, reason
    quote_dt = datetime.strptime(quote_time, "%Y%m%d%H%M%S").replace(tzinfo=SHANGHAI)
    cutoff_dt = datetime.fromisoformat(cutoff_iso)
    if quote_dt.date().isoformat() != trade_date:
        quote_day = quote_dt.date().isoformat()
        reason = f"quote_snapshot：实时快照日期 {quote_day} 与目标交易日 {trade_date} 不符"
        return {
            "status": "after_cutoff",
            "source": snapshot.get("source"),
            "fetched_at": snapshot.get("fetched_at"),
            "quote_time": quote_time,
            "cutoff": cutoff_iso,
            "reason": reason,
        }, reason
    if slot != "close" and quote_dt > cutoff_dt + timedelta(seconds=tolerance_seconds):
        reason = f"quote_snapshot：实时快照时点 {quote_dt.isoformat()} 晚于目标截止 {cutoff_iso}"
        return {
            "status": "after_cutoff",
            "source": snapshot.get("source"),
            "fetched_at": snapshot.get("fetched_at"),
            "quote_time": quote_time,
            "cutoff": cutoff_iso,
            "reason": reason,
        }, reason
    return snapshot, None


def _extract_ready_window_ranges(evidence: dict) -> dict[str, tuple[str, str]]:
    recent = evidence.get("recent_windows")
    if not isinstance(recent, dict):
        return {}
    windows = recent.get("windows")
    if not isinstance(windows, dict):
        return {}
    ranges: dict[str, tuple[str, str]] = {}
    for key, item in windows.items():
        if (
            isinstance(item, dict)
            and item.get("status") == "ready"
            and isinstance(item.get("start_minute"), str)
            and isinstance(item.get("end_minute"), str)
        ):
            ranges[key] = (item["start_minute"], item["end_minute"])
    return ranges


def _order_flow_window_deltas(
    klines: list[str],
    window_ranges: dict[str, tuple[str, str]],
    continuous_minutes: list[str],
) -> dict[str, dict[str, object]]:
    by_minute: dict[str, tuple[float, float, float, float, float]] = {}
    for line in klines:
        parts = str(line).split(",")
        if len(parts) < 6 or " " not in parts[0]:
            continue
        minute = parts[0].split(" ", 1)[1]
        try:
            values = tuple(float(parts[i]) for i in range(1, 6))
        except ValueError:
            continue
        by_minute[minute] = values

    minute_index = {minute: idx for idx, minute in enumerate(continuous_minutes)}
    deltas: dict[str, dict[str, object]] = {}
    for key, (start_m, end_m) in window_ranges.items():
        if end_m not in by_minute:
            deltas[key] = {
                "status": "unavailable",
                "start_minute": start_m,
                "end_minute": end_m,
                "reason": f"缺少截止分钟 {end_m} 资金流记录",
            }
            continue
        baseline_minute: str | None = None
        if start_m == "09:31":
            base = (0.0, 0.0, 0.0, 0.0, 0.0)
        else:
            idx = minute_index.get(start_m)
            if idx is None or idx == 0:
                deltas[key] = {
                    "status": "unavailable",
                    "start_minute": start_m,
                    "end_minute": end_m,
                    "reason": "缺少窗口前序基准分钟",
                }
                continue
            baseline_minute = continuous_minutes[idx - 1]
            if baseline_minute not in by_minute:
                deltas[key] = {
                    "status": "unavailable",
                    "start_minute": start_m,
                    "end_minute": end_m,
                    "baseline_minute": baseline_minute,
                    "reason": f"缺少基准分钟 {baseline_minute} 资金流记录",
                }
                continue
            base = by_minute[baseline_minute]
        end_vals = by_minute[end_m]
        deltas[key] = {
            "status": "ready",
            "start_minute": start_m,
            "end_minute": end_m,
            "baseline_minute": baseline_minute,
            "main_cny": round(end_vals[0] - base[0], 2),
            "small_cny": round(end_vals[1] - base[1], 2),
            "mid_cny": round(end_vals[2] - base[2], 2),
            "large_cny": round(end_vals[3] - base[3], 2),
            "super_cny": round(end_vals[4] - base[4], 2),
        }
    return deltas


def _supplemental_receipt(payload: dict, out_path: Path, *, cache_hit: bool) -> dict:
    available_sections = [
        name
        for name in SUPPLEMENTAL_SECTIONS
        if isinstance(payload.get(name), dict)
        and payload[name].get("status") not in {"unavailable", "after_cutoff"}
    ]
    gaps = list(payload.get("gaps") or [])
    receipt_data = {
        "supplemental_file": str(out_path),
        "supplemental_sha256": hashlib.sha256(out_path.read_bytes()).hexdigest(),
        "status": "ready" if not gaps else "partial",
        "cache_hit": cache_hit,
        "available_sections": available_sections,
        "gaps": gaps,
    }
    if isinstance(payload.get("recent_windows"), dict):
        receipt_data["recent_windows"] = payload["recent_windows"]
    if isinstance(payload.get("session_breakdown"), dict):
        receipt_data["session_breakdown"] = payload["session_breakdown"]
    return receipt_data


async def collect_supplemental(
    settings: Settings,
    evidence: dict,
    evidence_path: Path,
    *,
    include_disclosures: bool | None = None,
    refresh: bool = False,
) -> dict:
    """采集标准补充交叉验证资料并写入同目录 supplemental-evidence.json。"""
    storage = FileStorage(settings.research.storage_path(), settings.research.storage)
    out_path = evidence_path.parent / "supplemental-evidence.json"
    if not refresh and out_path.is_file():
        existing = storage.read_json(out_path)
        if existing.get("evidence_request_id") == evidence["request_id"]:
            return _supplemental_receipt(existing, out_path, cache_hit=True)

    binding = evidence["binding"]
    symbol = binding["symbol"]
    trade_date = binding["trade_date"]
    slot = binding["slot"]
    cutoff_iso = binding["cutoff"]
    cutoff_hhmm = cutoff_iso[11:16]
    cutoff_time = f"{cutoff_hhmm}:00"
    evidence_mode = evidence.get("evidence_mode")
    previous = (evidence.get("data_gate") or {}).get("previous_session")
    secid = etf_secid(symbol)
    fetch_disclosures = slot == "close" if include_disclosures is None else include_disclosures
    daily_max_date = trade_date if slot == "close" else previous
    window_ranges = _extract_ready_window_ranges(evidence)
    continuous_minutes = list(evidence.get("continuous_minutes") or [])

    gaps: list[str] = []
    payload: dict[str, object] = {
        "format": "volume-price-supplemental-v1",
        "symbol": symbol,
        "trade_date": trade_date,
        "previous_session": previous,
        "slot": slot,
        "cutoff": cutoff_iso,
        "timezone": "Asia/Shanghai",
        "context_version": binding["context_version"],
        "evidence_request_id": evidence["request_id"],
        "collected_at": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
    }

    timeout = settings.research.data.sources.eastmoney.timeout_seconds
    async with httpx.AsyncClient(
        timeout=timeout,
        headers={"Referer": "https://quote.eastmoney.com/", "User-Agent": "Mozilla/5.0"},
    ) as client:
        sources = SupplementalSources(settings.research.data, client)

        async def run_part(name: str, coro):
            try:
                return name, await coro, None
            except (OSError, httpx.HTTPError, RuntimeError, ValueError, TimeoutError) as exc:
                return name, None, f"{name}：{exc}"

        tdx_kwargs: dict[str, object] = {
            "cutoff_time": None if slot == "close" else cutoff_time,
        }
        if window_ranges:
            tdx_kwargs["recent_windows"] = window_ranges
        tasks = [
            run_part(
                "tdx_ticks",
                sources.fetch_tdx_ticks(symbol, trade_date, **tdx_kwargs),
            ),
            run_part(
                "order_flow_intraday",
                sources.fetch_order_flow_intraday(secid, trade_date, cutoff_minute=cutoff_hhmm),
            ),
        ]
        if daily_max_date is not None:
            tasks.append(
                run_part(
                    "order_flow_daily",
                    sources.fetch_order_flow_daily(secid, max_date=daily_max_date),
                )
            )
        else:
            gap = "order_flow_daily：缺少上一交易日上界，跳过日线资金流以防前视偏差"
            gaps.append(gap)
            payload["order_flow_daily"] = {"status": "unavailable", "error": gap, "klines": []}

        if evidence_mode == "事后重建" and slot != "close":
            gap = f"quote_snapshot：事后重建（目标截止 {cutoff_iso}），跳过当前实时快照以防前视偏差"
            gaps.append(gap)
            payload["quote_snapshot"] = {
                "status": "after_cutoff",
                "cutoff": cutoff_iso,
                "reason": gap,
            }
        else:
            tasks.append(run_part("quote_snapshot", sources.fetch_quote_snapshot(symbol)))

        if fetch_disclosures:
            disclosure_days = [d for d in (previous, trade_date) if d]
            tasks.append(
                run_part(
                    "exchange_disclosures",
                    sources.fetch_exchange_disclosures(symbol, disclosure_days),
                )
            )

        for name, value, err in await asyncio.gather(*tasks):
            if err is not None:
                gaps.append(err)
                payload[name] = {"status": "unavailable", "error": err}
                continue
            if name == "quote_snapshot" and isinstance(value, dict):
                gated, gate_gap = _apply_quote_snapshot_gate(
                    value, trade_date=trade_date, slot=slot, cutoff_iso=cutoff_iso
                )
                payload[name] = gated
                if gate_gap is not None:
                    gaps.append(gate_gap)
                continue
            payload[name] = value
            if name == "exchange_disclosures" and isinstance(value, dict):
                for sub_key in ("fund_shares", "margin"):
                    day_info = (value.get(sub_key) or {}).get(trade_date)
                    if isinstance(day_info, dict) and day_info.get("status") != "ready":
                        gaps.append(f"{sub_key}({trade_date})：{day_info.get('status')}")

    flow_section = payload.get("order_flow_intraday")
    flow_klines = (
        flow_section.get("klines")
        if isinstance(flow_section, dict) and isinstance(flow_section.get("klines"), list)
        else []
    )
    tdx_section = payload.get("tdx_ticks")
    if window_ranges:
        flow_deltas = (
            _order_flow_window_deltas(flow_klines, window_ranges, continuous_minutes)
            if flow_klines
            else {}
        )
        tdx_by_window = (
            tdx_section.get("by_recent_window")
            if isinstance(tdx_section, dict)
            and isinstance(tdx_section.get("by_recent_window"), dict)
            else {}
        )
        payload["recent_windows"] = {
            key: {
                "start_minute": start_m,
                "end_minute": end_m,
                "order_flow": flow_deltas.get(key),
                "tdx_ticks": tdx_by_window.get(key),
            }
            for key, (start_m, end_m) in window_ranges.items()
        }

    session_seg_raw = (evidence.get("session_breakdown") or {}).get("segments")
    if slot == "close" and isinstance(session_seg_raw, dict):
        seg_ranges = {
            key: (item["start_minute"], item["end_minute"])
            for key, item in session_seg_raw.items()
            if isinstance(item, dict)
            and item.get("status") == "ready"
            and isinstance(item.get("start_minute"), str)
            and isinstance(item.get("end_minute"), str)
        }
        if seg_ranges:
            seg_flow = (
                _order_flow_window_deltas(flow_klines, seg_ranges, continuous_minutes)
                if flow_klines
                else {}
            )
            tdx_by_session = (
                tdx_section.get("by_session")
                if isinstance(tdx_section, dict) and isinstance(tdx_section.get("by_session"), dict)
                else {}
            )
            tdx_cont = (
                tdx_section.get("continuous")
                if isinstance(tdx_section, dict) and isinstance(tdx_section.get("continuous"), dict)
                else None
            )
            tdx_map = {
                "full_day": tdx_cont,
                "morning": tdx_by_session.get("morning"),
                "afternoon": tdx_by_session.get("afternoon"),
            }
            payload["session_breakdown"] = {
                key: {
                    "start_minute": start_m,
                    "end_minute": end_m,
                    "order_flow": seg_flow.get(key),
                    "tdx_ticks": tdx_map.get(key),
                }
                for key, (start_m, end_m) in seg_ranges.items()
            }

    payload["gaps"] = gaps
    storage.write_json(out_path, payload)
    return _supplemental_receipt(payload, out_path, cache_hit=False)
