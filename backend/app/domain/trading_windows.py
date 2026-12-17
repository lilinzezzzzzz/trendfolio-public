"""量价采集的连续竞价窗口、历史样本和波段区间。"""

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.config import SHANGHAI
from app.domain.volume_windows import HISTORY_PERIODS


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


def history_days(context: dict, day: str) -> list[str]:
    sessions = context["calendar"]["sessions"]
    if sessions != sorted(set(sessions)):
        raise ValueError("冻结交易日历顺序或唯一性无效")
    pos = sessions.index(day)
    selected = sessions[max(0, pos - max(HISTORY_PERIODS)) : pos]
    return [date.fromisoformat(s).isoformat() for s in selected]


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
