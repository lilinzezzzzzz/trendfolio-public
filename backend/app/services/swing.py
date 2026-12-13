"""从已确认的波段起点生成各交易日独立的连续竞价区间。"""

from dataclasses import dataclass
from datetime import date, datetime

from app.config import SHANGHAI
from app.services.volume_price import window_minutes


@dataclass(frozen=True)
class SwingWindow:
    start: str
    confirmed_at: str
    ranges: dict[str, list[str]]


def swing_window(
    sessions: list[str],
    symbol: str,
    cutoff: datetime,
    times: list[str],
    start: str | None,
    confirmed_at: str | None,
) -> SwingWindow | None:
    if start is None and confirmed_at is None:
        return None
    if not start or not confirmed_at:
        raise ValueError("请同时提供波段起始分钟和确认时间")
    try:
        stamps = [datetime.strptime(s, "%Y-%m-%dT%H:%M") for s in (start, confirmed_at)]
    except ValueError as exc:
        raise ValueError("波段时间须为北京时间 YYYY-MM-DDTHH:MM") from exc
    first, confirmed = (stamp.replace(tzinfo=SHANGHAI) for stamp in stamps)
    if (
        not first <= confirmed <= cutoff
        or first.strftime("%Y-%m-%dT%H:%M") != start
        or confirmed.strftime("%Y-%m-%dT%H:%M") != confirmed_at
    ):
        raise ValueError("波段起点、确认时间和截止时点须依次递增且格式规范")
    today = cutoff.date().isoformat()
    if first.date().isoformat() not in sessions or today not in sessions:
        raise ValueError("波段起点或截止日不在冻结交易日历内")
    days = sessions[sessions.index(first.date().isoformat()) : sessions.index(today) + 1]
    if not days or days != sorted(set(days)):
        raise ValueError("波段交易日历顺序或唯一性无效")
    if len(days) > 60:
        raise ValueError("单次波段采集最多覆盖 60 个交易日")
    ranges = {}
    for day in days:
        if day == today:
            minutes = times
        else:
            _, minutes = window_minutes(date.fromisoformat(day), "close", None, cutoff, symbol)
        if day == days[0]:
            if start[11:] not in minutes:
                raise ValueError("波段起点须为已完成的连续竞价分钟标签")
            minutes = minutes[minutes.index(start[11:]) :]
        ranges[day] = minutes
    return SwingWindow(start, confirmed_at, ranges)
