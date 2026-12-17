"""有出处的年度交易日历资源读取。"""

import json
from datetime import date, timedelta
from pathlib import Path

from app.errors import DomainError
from app.schemas.market import CalendarInput


def verified_calendar(year: int) -> CalendarInput:
    path = Path(__file__).resolve().parents[1] / "resources" / f"exchange_calendar_{year}.json"
    if not path.is_file():
        raise DomainError(f"尚无经过来源核实的{year}年度日历；禁止把工作日冒充交易日")
    data = json.loads(path.read_text())
    closed = set()
    for start, end in data["holiday_ranges"]:
        day = date.fromisoformat(start)
        while day <= date.fromisoformat(end):
            closed.add(day)
            day += timedelta(days=1)
    start, end = date(year, 1, 1), date(year, 12, 31)
    day, sessions = start, []
    while day <= end:
        if day.weekday() < 5 and day not in closed:
            sessions.append(day)
        day += timedelta(days=1)
    return CalendarInput(
        source=data["source"], coverage_start=start, coverage_end=end, sessions=sessions
    )
