"""快照验证的时间表、样本契约和同轮核对规则。"""

import math
from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal, get_args

from pydantic import AwareDatetime, Field

from app.config import SHANGHAI
from app.schemas.common import StrictModel

SYMBOLS = ("588170", "515880")
type Source = Literal["hithink", "tencent", "sina"]
SOURCES: tuple[Source, ...] = get_args(Source.__value__)
WINDOWS = ("09:30", "10:15", "11:25", "13:00", "14:50")
STATIC = ("11:35", "12:59", "15:10")
STEP = 5
ROUNDS = 5 * 60 // STEP
TICK = Decimal("0.001")
MIN_EVENTS = 20
type Metric = dict[str, Any]


def slots(day: date, window: str) -> list[datetime]:
    if window not in WINDOWS + STATIC:
        raise ValueError("未知验证窗口")
    first = datetime.combine(day, time.fromisoformat(window), SHANGHAI)
    count = ROUNDS if window in WINDOWS else 1
    return [first + timedelta(seconds=i * STEP) for i in range(count)]


def minute_labels(window: str) -> list[str]:
    if window in STATIC:
        return ["15:00" if window == "15:10" else "11:30"]
    start = datetime.strptime(window, "%H:%M")
    return [(start + timedelta(minutes=i)).strftime("%H:%M") for i in range(1, 6)]


class Quote(StrictModel):
    timestamp: AwareDatetime
    price: Decimal = Field(gt=0)
    previous: Decimal = Field(gt=0)
    opening: Decimal | None = Field(gt=0)
    high: Decimal | None = Field(gt=0)
    low: Decimal | None = Field(gt=0)
    shares: Decimal = Field(ge=0)
    amount: Decimal | None = Field(ge=0)


class Attempt(StrictModel):
    source: Source
    started: AwareDatetime
    received: AwareDatetime
    elapsed_ms: float = Field(ge=0)
    quote: Quote | None = None
    error: str | None = None
    retry: bool = False
    raw_hash: str | None = None

    def issue(self, planned: datetime) -> str | None:
        if self.error or self.quote is None:
            return self.error or "empty"
        stamp = self.quote.timestamp.astimezone(SHANGHAI)
        if stamp.date() != planned.date():
            return "wrong_day"
        if stamp > self.received:
            return "future"
        if self.received < self.started:
            return "clock"
        return None


class Sample(StrictModel):
    symbol: Literal["588170", "515880"]
    window: str
    planned: AwareDatetime
    attempts: list[Attempt] = Field(min_length=3, max_length=6)


def distribution(values: list[float]) -> Metric:
    ordered = sorted(values)
    if not ordered:
        return {"count": 0, "p50": None, "p95": None, "max": None}
    return {
        "count": len(values),
        "p50": round(ordered[math.ceil(len(values) * 0.5) - 1], 3),
        "p95": round(ordered[math.ceil(len(values) * 0.95) - 1], 3),
        "max": round(ordered[-1], 3),
    }


def source_stats(samples: list[Sample], name: str) -> Metric:
    errors: Counter[str] = Counter()
    elapsed, ages, retries = [], [], []
    decreased = unchanged = 0
    prior = None
    for sample in samples:
        for attempt in sample.attempts:
            if attempt.source != name:
                continue
            issue = attempt.issue(sample.planned)
            if attempt.retry:
                retries.append(issue is None)
                continue
            if issue:
                errors[issue] += 1
            if attempt.error != "cooldown":
                elapsed.append(attempt.elapsed_ms)
            if attempt.quote:
                stamp = attempt.quote.timestamp
                ages.append((attempt.received - stamp).total_seconds())
                if prior and prior[0] == sample.window:
                    decreased += stamp < prior[1]
                    unchanged += stamp == prior[1]
                prior = sample.window, stamp
    return {
        "first_success": len(samples) - errors.total(),
        "errors": dict(errors),
        "retry_count": len(retries),
        "retry_success": sum(retries),
        "elapsed_ms": distribution(elapsed),
        "timestamp_age_s": distribution(ages),
        "timestamp_regressions": decreased,
        "timestamp_unchanged": unchanged,
        "negative_ages": sum(age < 0 for age in ages),
    }


def compare_sample(sample: Sample) -> tuple[Metric, dict[str, Quote]]:
    attempts = [a for a in sample.attempts if not a.retry]
    if len(attempts) != 3 or {a.source for a in attempts} != set(SOURCES):
        raise ValueError("采样缺少首轮请求或来源重复")
    starts = [a.started for a in attempts]
    skew = (max(starts) - min(starts)).total_seconds()
    detail: Metric = {"planned": sample.planned.isoformat(), "start_skew_ms": round(skew * 1000, 3)}
    usable = {a.source: a.quote for a in attempts if a.quote and not a.issue(sample.planned)}
    if skew > 0.5 or any(abs((t - sample.planned).total_seconds()) > 1 for t in starts):
        detail["excluded"] = "unsynchronized"
    elif len(usable) < 3:
        detail["excluded"] = "invalid"
    else:
        h, t, s = (usable[name] for name in SOURCES)
        detail["differences"] = {}
        detail["quote_age_s"] = {
            a.source: (a.received - a.quote.timestamp).total_seconds() for a in attempts if a.quote
        }
        for name, other in (("tencent", t), ("sina", s)):
            diff = {}
            for key in ("price", "previous", "opening", "high", "low", "shares", "amount"):
                left, right = getattr(h, key), getattr(other, key)
                diff[key] = str(left - right) if left is not None and right is not None else None
            diff["change_pp"] = str(
                round(100 * (h.price / h.previous - other.price / other.previous), 6)
            )
            detail["differences"][name] = diff
        if t.price != s.price:
            detail["excluded"] = "reference_disagreement"
        else:
            detail["ticks"] = float((h.price - t.price) / TICK)
            return detail, usable
    return detail, {}


def analyze(samples: list[Sample]) -> Metric:
    """仅连续有效的首轮样本参与跟随统计。共识消失时终止匹配，防止价格折返误配。"""
    details, delays, stalls, ticks = [], [], [], []
    previous: dict[str, Quote] = {}
    last: Sample | None = None
    pending: datetime | None = None
    frozen: datetime | None = None
    advances = events = prev_checks = prev_errors = 0
    for sample in samples:
        detail, current = compare_sample(sample)
        details.append(detail)
        if (
            last is None
            or sample.window != last.window
            or (sample.planned - last.planned).total_seconds() != STEP
            or not current
        ):
            previous = {}
            pending = frozen = None
        if not current:
            last = sample
            continue
        h, t, s = (current[k] for k in SOURCES)
        ticks.append(abs(detail["ticks"]))
        if t.previous == s.previous:
            prev_checks += 1
            prev_errors += h.previous != t.previous
        if previous and last:
            old, ot, os = (previous[k] for k in SOURCES)
            moved = t.shares > ot.shares and s.shares > os.shares
            if t.price != ot.price:
                pending = None
                if moved and old.price == ot.price:
                    pending = sample.planned
                    events += 1
            if pending and h.price == t.price:
                # 首次同价时缺少成交量确认，后续同价增量不能反推到价时间。
                if h.shares > old.shares:
                    lag = (sample.planned - pending).total_seconds()
                    delays.append(lag)
                    detail["follow_s"] = lag
                pending = None
            if (h.price, h.shares, h.amount) == (old.price, old.shares, old.amount):
                if frozen is None:
                    frozen, advances = last.planned, 0
                advances += moved
                if (sample.planned - frozen).total_seconds() >= 30 and advances >= 2:
                    if not stalls or stalls[-1]["start"] != frozen.isoformat():
                        stalls.append({"start": frozen.isoformat()})
                    stalls[-1]["end"] = sample.planned.isoformat()
            else:
                frozen = None
        previous, last = current, sample
    sources = {name: source_stats(samples, name) for name in SOURCES}
    primary = sources["hithink"]
    success = primary["first_success"] / len(samples) if samples else None
    within = sum(t <= 1 for t in ticks) / len(ticks) if ticks else None
    follow = distribution(delays)
    latency = primary["elapsed_ms"]["p95"]
    enough = (
        len(samples) >= 60
        and len(ticks) >= max(50, 0.8 * len(samples))
        and len(delays) >= MIN_EVENTS
    )
    verdict = "样本不足"
    if (
        primary["errors"].get("wrong_day")
        or len(stalls) > 1
        or (len(samples) >= 60 and success is not None and success < 0.98)
    ):
        verdict = "不宜作为实时主源"
    elif enough and success is not None and within is not None and latency is not None:
        if success < 0.98 or latency > 3000 or follow["p95"] > 15 or within < 0.95:
            verdict = "不宜作为实时主源"
        elif (
            success >= 0.995
            and latency <= 1000
            and follow["p95"] <= 5
            and within >= 0.99
            and not stalls
            and not primary["timestamp_regressions"]
            and not prev_errors
            and prev_checks == len(ticks)
            and len(delays) == events
        ):
            verdict = "观测表现良好"
        else:
            verdict = "需复核"
    return {
        "rounds": len(samples),
        "sources": sources,
        "success_rate": success,
        "consensus": len(ticks),
        "within_tick_rate": within,
        "previous_checks": prev_checks,
        "previous_mismatches": prev_errors,
        "excluded": dict(Counter(d["excluded"] for d in details if "excluded" in d)),
        "events": events,
        "unmatched": events - len(delays),
        "follow_s": follow,
        "stalls": stalls,
        "verdict": verdict,
        "details": details,
    }


def minute_check(window: str, samples: list[Sample], data: Metric) -> Metric:
    """动态快照只查对应分钟的价域。静态检查点单独核对午收、日收。"""
    checks = {}
    for label in minute_labels(window):
        rows = {
            source: data.get(source, {}).get("bars", {}).get(label)
            for source in ("tdx", "eastmoney")
        }
        valid = [bar for bar in rows.values() if bar]
        check: Metric = {"bars": rows}
        if label == "11:30" and rows["tdx"]:
            # 旧批次没有标签依据，不能反推为通达信原生标签。
            check["tdx_label"] = data["tdx"].get("tdx_label")
        if len(valid) == 2:
            check["close_match"] = valid[0]["close"] == valid[1]["close"]
        for sample in samples:
            stamp = sample.planned.astimezone(SHANGHAI)
            if window in WINDOWS and (stamp + timedelta(minutes=1)).strftime("%H:%M") != label:
                continue
            first = next(a for a in sample.attempts if a.source == "hithink" and not a.retry)
            if first.quote is None or first.issue(sample.planned):
                continue
            price = float(first.quote.price)
            if window in STATIC:
                check["close_differences"] = {
                    name: round(price - bar["close"], 6) for name, bar in rows.items() if bar
                }
            elif valid:
                check["checked"] = check.get("checked", 0) + 1
                if not any(bar["low"] <= price <= bar["high"] for bar in valid):
                    check.setdefault("outside", []).append(stamp.isoformat())
        checks[label] = check
    return checks


def summarize(windows: list[str], samples: list[Sample], minutes: Metric) -> Metric:
    results = {}
    planned = ROUNDS * sum(w in WINDOWS for w in windows)
    for symbol in SYMBOLS:
        selected = [s for s in samples if s.symbol == symbol]
        summary = analyze([s for s in selected if s.window in WINDOWS])
        summary["planned"] = planned
        summary["missing"] = planned - summary["rounds"]
        summary["windows"] = {}
        summary["static_checks"] = {}
        summary["static_errors"] = {}
        summary["missing_static"] = []
        summary["missing_minutes"] = {"tdx": 0, "eastmoney": 0}
        for window in windows:
            group = [sample for sample in selected if sample.window == window]
            stats = analyze(group)
            refs = minutes.get(window, {}).get(symbol, {})
            stats["minutes"] = minute_check(window, group, refs)
            for name in summary["missing_minutes"]:
                summary["missing_minutes"][name] += sum(
                    row["bars"][name] is None for row in stats["minutes"].values()
                )
            if window in STATIC:
                # 静态点不进入动态分母，但跨日错误与缺失仍影响整批判读。
                errors = {
                    name: source["errors"]
                    for name, source in stats["sources"].items()
                    if source["errors"]
                }
                if errors:
                    summary["static_errors"][window] = errors
                if stats["verdict"] == "不宜作为实时主源":
                    summary["verdict"] = stats["verdict"]
                if not group:
                    summary["missing_static"].append(window)
                else:
                    snapshot = next(
                        a for a in group[0].attempts if a.source == "hithink" and not a.retry
                    )
                    if snapshot.quote and not snapshot.issue(group[0].planned):
                        summary["static_checks"][window] = snapshot.quote.model_dump(mode="json")
                stats["quotes"] = [
                    attempt.model_dump(mode="json")
                    for sample in group
                    for attempt in sample.attempts
                    if not attempt.retry
                ]
            summary["windows"][window] = stats
        if summary["verdict"] == "观测表现良好":
            if summary["missing"] or summary["missing_static"]:
                summary["verdict"] = "采样未完成"
            elif summary["static_errors"]:
                summary["verdict"] = "需复核"
            elif any(summary["missing_minutes"].values()):
                summary["verdict"] = "分钟证据待补"
        morning = summary["static_checks"].get("11:35")
        lunch = summary["static_checks"].get("12:59")
        if morning and lunch:
            summary["lunch"] = {
                "timestamp_changed": morning["timestamp"] != lunch["timestamp"],
                "market_fields_changed": [
                    key
                    for key in ("price", "shares", "amount")
                    if (Decimal(morning[key]) if morning[key] is not None else None)
                    != (Decimal(lunch[key]) if lunch[key] is not None else None)
                ],
            }
        results[symbol] = summary
    return results
