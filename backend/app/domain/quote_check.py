"""盘中同轮快照的独立核验，不向分钟行情或成交分类回填。"""

from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Any

from app.config import SHANGHAI
from app.domain.snapshot_validation import TICK
from app.domain.trade_flow import QUOTE_TOLERANCE_SECONDS, tencent_quote_time


def live_window(cutoff: datetime, now: datetime) -> bool:
    local = now.astimezone(SHANGHAI)
    clock = local.time()
    return cutoff <= now <= cutoff + timedelta(seconds=QUOTE_TOLERANCE_SECONDS) and (
        time(9, 30) <= clock < time(11, 30) or time(13) <= clock < time(14, 57)
    )


def _number(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        parsed = Decimal(str(value))
    except ArithmeticError:
        return None
    return parsed if parsed.is_finite() and parsed >= 0 else None


def check_quotes(
    snapshot: dict[str, Any],
    reference: dict[str, Any],
    *,
    cutoff: datetime,
    symbol: str,
    shares_per_lot: int,
) -> dict[str, Any]:
    """正差表示同花顺较大。时间错位时只报告原因，不计算跨时点价差。"""
    stamp = datetime.fromisoformat(snapshot["snapshot_time"])
    fetched = datetime.fromisoformat(snapshot["fetched_at"])
    if not live_window(cutoff, fetched) or stamp.date() != cutoff.date() or stamp > fetched:
        return {"status": "unavailable", "warnings": ["同花顺快照日期或取得时点越界"]}
    result = {
        **snapshot,
        "scope": "独立采集时点，仅用于核验，不作为截止分钟信号",
        "reference": "腾讯行情",
        "status": "unavailable",
    }
    parsed = reference.get("parsed") or {}
    if reference.get("status") != "ready" or parsed.get("symbol") != symbol:
        return {**result, "warnings": ["腾讯同标的快照不可用"]}
    try:
        quoted = tencent_quote_time(parsed["quote_time"])
        received = datetime.fromisoformat(reference["fetched_at"])
    except KeyError, ValueError, TypeError:
        return {**result, "warnings": ["腾讯快照时间无效"]}
    result["reference_quote_time"] = quoted.isoformat()
    result["reference_fetched_at"] = received.isoformat()
    skew = (stamp - quoted).total_seconds()
    result["timestamp_difference_seconds"] = skew
    if (
        received.tzinfo is None
        or quoted > received
        or quoted.date() != cutoff.date()
        or not live_window(cutoff, received)
        or abs((fetched - received).total_seconds()) > 5
        or abs(skew) > 5
        or (received - quoted).total_seconds() > 10
        or (fetched - stamp).total_seconds() > 10
    ):
        return {**result, "warnings": ["快照时间异常、滞后或两源时差超过 5 秒"]}
    quote = snapshot["quote"]
    warnings = []
    differences = {}
    for key, field, other, label in (
        ("price", "last_price", "price", "最新价"),
        ("volume_shares", "volume", "volume_lots", "累计成交量"),
        ("amount_cny", "turnover", "amount_cny", "累计成交额"),
    ):
        left, right = _number(quote[field]), _number(parsed.get(other))
        if left is None or right is None or (key == "price" and not (left and right)):
            warnings.append(f"{label}缺失或无效")
            continue
        if key == "volume_shares":
            right *= shares_per_lot
        delta = left - right
        differences[key] = {"hithink": str(left), "tencent": str(right), "delta": str(delta)}
        if key == "price":
            if abs(delta) > TICK:
                warnings.append("最新价偏差超过一档")
        elif abs(delta) > right * Decimal("0.01"):
            warnings.append(
                f"{label}相对腾讯偏差超过 1%" if right else f"{label}腾讯为零且两源不一致"
            )
    for values, price, high, low in (
        (quote, "last_price", "high_price", "low_price"),
        (parsed, "price", "high", "low"),
    ):
        latest, top, bottom = (_number(values.get(k)) for k in (price, high, low))
        if latest and top and bottom and not bottom <= latest <= top:
            warnings.append("最新价超出当日高低区间")
            break
    left, right = _number(quote.get("prev_price")), _number(parsed.get("prev_close"))
    if not left or not right:
        warnings.append("昨收价缺失或无效")
    elif left != right:
        warnings.append("昨收价不一致")
    if "volume_shares" in differences and "amount_cny" in differences:
        for name, label in (("hithink", "同花顺"), ("tencent", "腾讯")):
            shares = Decimal(differences["volume_shares"][name])
            amount = Decimal(differences["amount_cny"][name])
            if bool(shares) != bool(amount):
                warnings.append(f"{label}累计成交量与成交额零值不一致")
    return {
        **result,
        "status": "review" if warnings else "ready",
        "differences": differences,
        "warnings": warnings,
    }
