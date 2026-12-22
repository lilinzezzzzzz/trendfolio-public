"""按已归类的成交和资金流记录计算分价分布与区间净额。"""

import math
import re
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from app.config import SHANGHAI
from app.domain.intraday import flow_ranges


def summarize_price_distribution(
    price_shares: dict[float, int],
    *,
    value_area_target: float = 0.70,
) -> dict[str, Any] | None:
    """按成交份数汇总分价筹码分布，计算成交峰值价（POC）与 70% 成交密集区。"""
    levels = sorted((price, shares) for price, shares in price_shares.items() if shares > 0)
    if not levels:
        return None
    total_shares = sum(shares for _, shares in levels)
    if total_shares <= 0:
        return None
    poc_idx = max(range(len(levels)), key=lambda idx: (levels[idx][1], levels[idx][0]))
    poc_price, poc_shares = levels[poc_idx]
    low_idx = poc_idx
    high_idx = poc_idx
    covered = poc_shares
    target_shares = total_shares * value_area_target
    while covered < target_shares and (low_idx > 0 or high_idx < len(levels) - 1):
        down_shares = levels[low_idx - 1][1] if low_idx > 0 else -1
        up_shares = levels[high_idx + 1][1] if high_idx < len(levels) - 1 else -1
        if up_shares > down_shares:
            high_idx += 1
            covered += up_shares
        elif down_shares > up_shares:
            low_idx -= 1
            covered += down_shares
        else:
            if low_idx > 0:
                low_idx -= 1
                covered += down_shares
            if high_idx < len(levels) - 1:
                high_idx += 1
                covered += up_shares
    return {
        "poc_price": poc_price,
        "poc_shares": poc_shares,
        "poc_ratio_pct": round(100.0 * poc_shares / total_shares, 2),
        "value_area_low": levels[low_idx][0],
        "value_area_high": levels[high_idx][0],
        "value_area_coverage_pct": round(100.0 * covered / total_shares, 2),
        "price_levels": len(levels),
    }


def continuous_flow(
    buy: dict[str, Any],
    sell: dict[str, Any],
    neutral: dict[str, Any],
    price_shares: dict[float, int] | None = None,
) -> dict[str, Any]:
    total_shares = buy["shares"] + sell["shares"] + neutral["shares"]
    total_amount = round(buy["amount_cny"] + sell["amount_cny"] + neutral["amount_cny"], 2)
    classified_amount = round(buy["amount_cny"] + sell["amount_cny"], 2)
    net_amount = round(buy["amount_cny"] - sell["amount_cny"], 2)
    net_ratio = round(100.0 * net_amount / total_amount, 4) if total_amount > 0 else None
    buy_ratio = (
        round(100.0 * buy["amount_cny"] / classified_amount, 2) if classified_amount > 0 else None
    )
    sell_ratio = (
        round(100.0 * sell["amount_cny"] / classified_amount, 2) if classified_amount > 0 else None
    )
    result: dict[str, Any] = {
        "buy": buy,
        "sell": sell,
        "neutral": neutral,
        "total_shares": total_shares,
        "total_amount_cny": total_amount,
        "net_amount_cny": net_amount,
        "net_ratio_pct": net_ratio,
        "buy_ratio_pct": buy_ratio,
        "sell_ratio_pct": sell_ratio,
    }
    if price_shares is not None:
        result["price_distribution"] = summarize_price_distribution(price_shares)
    return result


def volume_profile(days: list[str], records: dict, errors: dict, size: int) -> dict:
    sessions = days[-size:]
    gaps = {day: errors.get(day, "分笔未覆盖") for day in sessions if day not in records}
    result = {
        "days": size,
        "sessions": sessions,
        "valid_count": len(sessions) - len(gaps),
        "gaps": gaps,
    }
    if not gaps and len(sessions) == size:
        shares: Counter[float] = Counter()
        for day in sessions:
            for price, volume in records[day]["levels"].items():
                shares[float(price)] += volume
        result.update(summarize_price_distribution(dict(shares)) or {})
    return result


def recent_flows(current: dict, times: list[str], error: str | None) -> list[dict[str, Any]]:
    flows = []
    for key, (start, end) in flow_ranges(times).items():
        flow = current.get("by_recent_window", {}).get(key, {})
        item = {"start": start, "end": end}
        if not flow or not flow["total_shares"] or not current.get("pages_verified"):
            item["reason"] = error if error is not None else "分笔覆盖不足"
        else:
            item.update(
                buy_cny=flow["buy"]["amount_cny"],
                sell_cny=flow["sell"]["amount_cny"],
                buy_ratio_pct=flow["buy_ratio_pct"],
                net_amount_cny=flow["net_amount_cny"],
            )
            if flow["buy_ratio_pct"] is None:
                item["reason"] = "缺少已分类成交"
        flows.append(item)
    return flows


QUOTE_TOLERANCE_SECONDS = 120


def tencent_quote_time(value: str) -> datetime:
    if not re.fullmatch(r"[0-9]{14}", value):
        raise ValueError("腾讯报价时间戳格式无效")
    return datetime.strptime(value, "%Y%m%d%H%M%S").replace(tzinfo=SHANGHAI)


def apply_quote_snapshot_gate(
    snapshot: dict,
    *,
    trade_date: str,
    slot: str,
    cutoff_iso: str,
    tolerance_seconds: int = QUOTE_TOLERANCE_SECONDS,
) -> tuple[dict, str | None]:
    parsed = snapshot.get("parsed")
    quote_time = str((parsed or {}).get("quote_time") or "").strip()
    try:
        quote_dt = tencent_quote_time(quote_time)
    except ValueError:
        reason = f"quote_snapshot：报价时间戳缺失或格式无效（{quote_time or '空'}）"
    else:
        cutoff_dt = datetime.fromisoformat(cutoff_iso)
        if quote_dt.date().isoformat() != trade_date:
            quote_day = quote_dt.date().isoformat()
            reason = f"quote_snapshot：实时快照日期 {quote_day} 与目标交易日 {trade_date} 不符"
        elif slot != "close" and quote_dt > cutoff_dt + timedelta(seconds=tolerance_seconds):
            reason = (
                f"quote_snapshot：实时快照时点 {quote_dt.isoformat()} 晚于目标截止 {cutoff_iso}"
            )
        else:
            return snapshot, None
    return {
        "status": "after_cutoff",
        "source": snapshot.get("source"),
        "fetched_at": snapshot.get("fetched_at"),
        "quote_time": quote_time or None,
        "cutoff": cutoff_iso,
        "reason": reason,
    }, reason


def ready_ranges(section: dict | None, field: str) -> dict[str, tuple[str, str]]:
    windows = section.get(field) if isinstance(section, dict) else None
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


def order_flow_window_deltas(
    by_minute: dict[str, tuple[float, float, float, float, float]],
    window_ranges: dict[str, tuple[str, str]],
    continuous_minutes: list[str],
) -> dict[str, dict[str, object]]:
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


def comparable_daily_basis(bars: dict, days: list[str]) -> tuple[dict[str, float], float | None]:
    """仅使用原价与前复权价同源、同批、同价的历史交易日。"""
    qfq = {b["trade_date"]: b for b in bars["qfq"] if b["trade_date"] in days}
    result = {}
    previous_close = None
    for raw in bars["raw"]:
        day = raw["trade_date"]
        other = qfq.get(day)
        if not other or raw["adjustment"] != "raw" or other["adjustment"] != "qfq":
            continue
        if any(
            raw[k] != other[k] for k in ("source", "fetched_at", "open", "high", "low", "close")
        ):
            continue
        source = raw["source"].lower()
        if days and day == days[-1]:
            close = float(raw["close"])
            if math.isfinite(close) and close > 0:
                previous_close = close
        if source.startswith("tdx"):
            result[day] = float(raw["volume"])
        elif source.startswith(("eastmoney", "akshare")):
            result[day] = float(raw["volume"]) * 100
    return result, previous_close
