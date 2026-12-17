"""交易日历、日线可用日和午间快照的时点规则。调用方传入北京时间。"""

from datetime import date, datetime, time, timedelta

from app.config import SHANGHAI
from app.errors import DomainError
from app.schemas.market import CalendarInput, MarketImport
from app.schemas.workflow import IntradayInput


def daily_cutoff(now: datetime) -> date:
    return now.date() if now.time() >= time(15, 15) else now.date() - timedelta(days=1)


def expected_session(payload: CalendarInput | None, now: datetime) -> tuple[str | None, str | None]:
    if not payload:
        return None, "交易日历未导入，不能确认是否为最近已收盘交易日"
    if not (payload.coverage_start <= now.date() <= payload.coverage_end):
        return None, "交易日历没有覆盖今天，需更新日历"
    cutoff = daily_cutoff(now)
    candidates = [d for d in payload.sessions if d <= cutoff]
    if not candidates:
        return None, "日历没有足够的历史交易日"
    return max(candidates).isoformat(), None


def closed_bars(
    stored: list[dict[str, str]],
    now: datetime,
    expected: str | None,
    payload: CalendarInput | None,
    *,
    verified_only: bool,
) -> list[dict[str, str]]:
    cutoff = expected or daily_cutoff(now).isoformat()
    bars = [bar for bar in stored if bar["trade_date"] <= cutoff]
    if verified_only and (not expected or not payload):
        return []
    if not payload:
        return bars
    calendar_sessions = {day.isoformat() for day in payload.sessions}
    start, end = payload.coverage_start.isoformat(), payload.coverage_end.isoformat()
    return [
        bar
        for bar in bars
        if bar["trade_date"] in calendar_sessions
        or (not verified_only and not start <= bar["trade_date"] <= end)
    ]


def snapshot_matches(parsed: IntradayInput, symbol: str, now: datetime) -> bool:
    return parsed.symbol == symbol and parsed.fetched_at <= now + timedelta(seconds=5)


def midday_timestamp_valid(stamp: datetime, kind: str, now: datetime) -> bool:
    if stamp.tzinfo is None:
        return False
    local = stamp.astimezone(SHANGHAI)
    last = time(11, 31) if kind == "minute_bar_end" else time(13)
    return local.date() == now.date() and time(11, 25) <= local.time() < last and stamp <= now


def snapshot_usable(parsed: IntradayInput, symbol: str, now: datetime) -> bool:
    return snapshot_matches(parsed, symbol, now) and midday_timestamp_valid(
        parsed.as_of,
        parsed.timestamp_kind,
        now,
    )


def validated_sessions(data: MarketImport, now: datetime) -> set[date]:
    keys = {(b.trade_date, b.adjustment) for b in data.bars}
    if len(keys) != len(data.bars):
        raise DomainError("同一日期与复权口径存在重复记录")
    raw_dates = {b.trade_date for b in data.bars if b.adjustment == "raw"}
    adjusted_dates = {b.trade_date for b in data.bars if b.adjustment == "qfq"}
    if not raw_dates or raw_dates != adjusted_dates:
        raise DomainError("必须同时提供日期完全匹配的 raw 未复权和 qfq 前复权序列")
    if any(b.trade_date > now.date() for b in data.bars):
        raise DomainError("不接受未来行情")
    if daily_cutoff(now) < now.date() and now.date() in raw_dates:
        raise DomainError("15:15之前不接收当日K线，避免把未收盘数据当最终日线")
    return raw_dates
