"""按指定时点检查日线批次、交易日覆盖和最近采集状态。"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from app.schemas.market import CalendarInput


@dataclass(frozen=True)
class SyncAttempt:
    status: str
    created_at: datetime
    detail: str


@dataclass
class DailySeries:
    raw: list[dict[str, str]] = field(default_factory=list)
    qfq: list[dict[str, str]] = field(default_factory=list)
    latest: SyncAttempt | None = None


def series_summary(rows: list[dict[str, str]]) -> dict[str, Any]:
    sources = {row["source"] for row in rows}
    return {
        "rows": len(rows),
        "first_date": rows[0]["trade_date"] if rows else None,
        "last_date": rows[-1]["trade_date"] if rows else None,
        "source": next(iter(sources)) if len(sources) == 1 else None,
        "fetched_at": rows[-1]["fetched_at"] if rows else None,
    }


def assess_material(
    series: DailySeries,
    target: dict[str, Any],
    calendar: CalendarInput | None,
    expected: str | None,
    calendar_warning: str | None,
    revision: dict[str, Any],
    now: datetime,
    minimum_bars: int,
    request_fingerprint: str,
) -> dict[str, Any]:
    symbol = target["symbol"]
    raw, qfq = series.raw, series.qfq
    reasons = []
    fingerprint = revision.get("request_fingerprint")
    needs_fetch = not raw or not qfq
    if needs_fetch:
        reasons.append("缺少成对的未复权与前复权日线")
    if expected and raw and qfq:
        if raw[-1]["trade_date"] != expected or qfq[-1]["trade_date"] != expected:
            needs_fetch = True
            reasons.append(f"行情未覆盖最近应完成交易日 {expected}")
        if {r["trade_date"] for r in raw} != {r["trade_date"] for r in qfq}:
            needs_fetch = True
            reasons.append("未复权与前复权日期不一致，需整段重新取数")
        sources = {r["source"] for r in raw + qfq}
        batches = {r["fetched_at"] for r in raw + qfq}
        if len(sources) != 1 or len(batches) != 1:
            needs_fetch = True
            reasons.append("来源或采集批次混合，不能复用为同一资料批次")
        else:
            try:
                timestamp = datetime.fromisoformat(next(iter(batches)))
                if timestamp.tzinfo is None or timestamp > now + timedelta(seconds=5):
                    raise ValueError("invalid fetched_at")
            except ValueError:
                needs_fetch = True
                reasons.append("采集时间缺少时区或晚于本次检查时间")
        if calendar:
            known_dates = {day.isoformat() for day in calendar.sessions}
            if any(
                row["trade_date"] > expected
                or (
                    calendar.coverage_start.isoformat()
                    <= row["trade_date"]
                    <= calendar.coverage_end.isoformat()
                    and row["trade_date"] not in known_dates
                )
                for row in raw + qfq
            ):
                needs_fetch = True
                reasons.append("已存日线包含未来、未完成或非交易日数据")
            if qfq:
                start = (
                    qfq[-minimum_bars]["trade_date"]
                    if minimum_bars and len(qfq) >= minimum_bars
                    else qfq[0]["trade_date"]
                )
                required = {day for day in known_dates if start <= day <= expected}
                if required - {row["trade_date"] for row in qfq}:
                    if fingerprint != request_fingerprint:
                        needs_fetch = True
                        reasons.append("研究窗口内存在缺失交易日")
                    else:
                        reasons.append("已按当前范围取数，缺失交易日仍需核实停牌或来源")
    if fingerprint and fingerprint != request_fingerprint:
        needs_fetch = True
        reasons.append("历史取数范围或行情源配置已变化")
    latest = series.latest
    fetched = qfq[-1]["fetched_at"] if qfq else None
    if (
        latest
        and latest.status == "failed"
        and (not fetched or latest.created_at >= datetime.fromisoformat(fetched))
    ):
        needs_fetch = True
        reasons.append("最近采集失败，需重新核实资料")
    if calendar_warning:
        reasons.append(calendar_warning)
    if len(qfq) < minimum_bars:
        reasons.append(f"不足{minimum_bars}个已收盘交易日，需核对来源范围或等待后续交易日")
        # 按完整范围请求后返回的短历史不反复取数，保留待核实或等待条件。
        if qfq and not fingerprint:
            needs_fetch = True
    calendar_ready = expected is not None
    if (
        calendar
        and minimum_bars
        and len(qfq) >= minimum_bars
        and qfq[-minimum_bars]["trade_date"] < calendar.coverage_start.isoformat()
    ):
        calendar_ready = False
        reasons.append(f"交易日历未覆盖用于判断的{minimum_bars}日样本")
    if not expected:
        needs_fetch = False
    ready = not reasons
    return {
        "symbol": symbol,
        "name": target["name"],
        "revision": revision.get("revision", 0),
        "can_reuse": not needs_fetch and expected is not None,
        "needs_fetch": needs_fetch,
        "analysis_ready": ready,
        "calendar_ready": calendar_ready,
        "state": "needs_calendar"
        if not expected
        else "needs_fetch"
        if needs_fetch
        else "reusable"
        if ready
        else "limited",
        "reasons": list(dict.fromkeys(reasons)),
        "raw": series_summary(raw),
        "qfq": series_summary(qfq),
    }
