"""按观察分钟计算换手。事后估算单独计算，不能填补当时可得证据的缺口。"""

from datetime import datetime
from math import fsum

from app.config import SHANGHAI
from app.domain.volume_windows import HISTORY_PERIODS, distribution, volume_sample
from app.schemas.turnover import ShareHistory


def _denominator(
    history: ShareHistory,
    sessions: list[str],
    day: str,
    minute: str,
    changes: list[str] | None,
    *,
    retrospective: bool,
) -> dict:
    if changes is None:
        return {"reason": "缺少份额变更口径"}
    cutoff = datetime.fromisoformat(f"{day}T{minute}").replace(tzinfo=SHANGHAI)
    prior = sessions[: sessions.index(day)]
    if not prior:
        return {"reason": "日历缺上一交易日"}
    for lag, stat_date in enumerate(reversed(prior), 1):
        if any(stat_date < event <= day for event in changes):
            return {"reason": "跨份额变更，分母不可比"}
        versions = history.observations.get(stat_date, [])
        for item in reversed(versions):
            available = item.disclosed_at or item.fetched_at
            if retrospective or available <= cutoff:
                return {"denominator": item.model_dump(mode="json"), "lag_sessions": lag}
        if retrospective:
            return {"reason": history.gaps.get(stat_date, "缺少上一交易日份额")}
    return {"reason": "截止时未留存可核实的已披露份额"}


def _sample(volume: dict, basis: dict) -> dict:
    result = {**basis, "volume_shares": volume.get("volume_shares")}
    if "reason" in volume:
        result.update(reason=volume["reason"], missing=volume.get("missing", []))
    elif "denominator" in basis:
        result["turnover_pct"] = 100 * volume["volume_shares"] / basis["denominator"]["shares"]
    return result


def _windows(windows: dict, day: str, bases: dict[str, dict]) -> dict:
    result = {}
    for key, window in windows.items():
        if window["status"] == "insufficient_minutes":
            result[key] = window
            continue
        current = _sample(window["current"], bases[day])
        samples = {d: _sample(v, bases[d]) for d, v in window["samples"].items()}
        periods = {
            f"{n}d": distribution(current, samples, n, "turnover_pct") for n in HISTORY_PERIODS
        }
        ready = all(p["status"] == "ready" for p in periods.values())
        result[key] = {
            "status": "ready" if ready else "partial",
            "start_minute": window["start_minute"],
            "end_minute": window["end_minute"],
            "current": current,
            "samples": samples,
            "periods": periods,
        }
    return result


def _swing(
    data: dict,
    ranges: dict[str, list[str]],
    bases: dict[str, dict],
    confirmed_at: str,
) -> dict:
    segments = {}
    gaps = {}
    for day, minutes in ranges.items():
        stats = volume_sample(data, day, minutes)
        segment = _sample(stats, bases[day])
        if "reason" in segment:
            gaps[day] = segment["reason"]
        segments[day] = {
            "start_minute": minutes[0],
            "end_minute": minutes[-1],
            "minute_count": len(minutes),
            **segment,
        }
    first, last = next(iter(ranges)), next(reversed(ranges))
    start, end = ranges[first][0], ranges[last][-1]
    rows = data["sessions"]
    opening = rows.get(first, {}).get(start, {}).get("open")
    close = rows.get(last, {}).get(end, {}).get("close")
    return {
        "status": "partial" if gaps else "ready",
        "start": f"{first}T{start}",
        "confirmed_at": confirmed_at,
        "end": f"{last}T{end}",
        "trading_days": len(segments),
        "segments": segments,
        "gaps": gaps,
        "turnover_pct": None if gaps else fsum(s["turnover_pct"] for s in segments.values()),
        "start_open": opening,
        "end_close": close,
        "change_pct": 100 * (close / opening - 1) if opening and close else None,
    }


def turnover_report(
    data: dict,
    windows: dict,
    history: ShareHistory,
    sessions: list[str],
    changes: list[str] | None,
    ranges: dict[str, list[str]],
    confirmed_at: str | None,
) -> dict:
    """sessions 覆盖统计日及目标日。每个历史窗口与当日同刻，波段按各段末分钟。"""
    day = sessions[-1]
    cumulative = windows["since_open"]
    cutoff = cumulative["end_minute"]
    report = {"fund_shares": history.model_dump(mode="json")}
    for mode in ("as_of", "retrospective"):

        def basis(d: str, end: str, retrospective: bool = mode == "retrospective") -> dict:
            return _denominator(history, sessions, d, end, changes, retrospective=retrospective)

        bases = {d: basis(d, cutoff) for d in [*cumulative["samples"], day]}
        series = {"windows": _windows(windows, day, bases)}
        if ranges and confirmed_at:
            daily = {d: basis(d, minutes[-1]) for d, minutes in ranges.items()}
            series["swing"] = _swing(data, ranges, daily, confirmed_at)
        report[mode] = series
    return report
