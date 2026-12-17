"""同节点分笔按日复用，保留历史日分价份数以便跨日重算。"""

import asyncio
import math
import struct
from datetime import date

from app.domain.intraday_trend import period_minutes
from app.domain.trade_flow import comparable_daily_basis, recent_flows, volume_profile
from app.domain.volume_windows import HISTORY_PERIODS
from app.infrastructure.files import FileStorage
from app.infrastructure.volume_price.archive import frozen_daily_bars
from app.infrastructure.volume_price.tick_cache import DistributionCache, WindowTickCache
from app.providers.volume_price_supplemental import SupplementalSources
from app.utils.hashing import json_sha256


async def _current_ticks(
    storage: FileStorage,
    sources: SupplementalSources,
    evidence: dict,
    feed: str,
    refresh: bool,
) -> dict:
    """同一时钟、节点与分段算法可复用，指数重试不再重复下载分笔。"""
    binding = evidence["binding"]
    symbol, day = binding["symbol"], binding["trade_date"]
    times = evidence["continuous_minutes"]
    ranges = {k: (v[0], v[-1]) for k, v in period_minutes(times).items()}
    include_close = binding.get("slot") == "close"
    identity = {
        "format": "intraday-ticks-v2",
        "symbol": symbol,
        "day": day,
        "feed": feed,
        "close": include_close,
        "minutes": times,
        "ranges": json_sha256(ranges),
    }
    cache = WindowTickCache(storage, identity)
    async with cache.lock():
        cached = None if refresh else cache.load()
        if cached is not None:
            return cached
        current = await sources.fetch_tdx_ticks(
            symbol,
            day,
            cutoff_time=times[-1] + ":00",
            recent_windows=ranges,
            feed=feed,
            include_close=include_close,
        )
        if (
            current.get("pages_verified")
            and not current.get("uncertain_minutes")
            and set(current.get("traded_minutes", [])) == set(times)
            and set(current.get("by_minute", {})) == set(times)
        ):
            cache.save(current)
        return current


async def tick_metrics(
    storage: FileStorage,
    sources: SupplementalSources,
    evidence: dict,
    days: list[str],
    changes: list[str] | None,
    refresh: bool,
) -> dict:
    symbol = evidence["binding"]["symbol"]
    today = evidence["binding"]["trade_date"]
    times = evidence["continuous_minutes"]
    feed = sources.primary_feed
    cache = DistributionCache(storage, symbol, feed)
    try:
        bars = frozen_daily_bars(storage, evidence)
        daily, previous_close = (
            comparable_daily_basis(bars, days) if bars is not None else ({}, None)
        )
    except KeyError, TypeError, ValueError, OSError:
        daily, previous_close = {}, None
    if not days or changes is None or any(days[-1] < event <= today for event in changes):
        previous_close = None
    records = {}
    errors = {}
    current = {}
    for day in [today, *reversed(days)]:
        if symbol.startswith("5") and date.fromisoformat(day) < date(2026, 7, 6):
            errors[day] = "旧交易时段分笔口径待核实"
        elif day != today and (changes is None or any(day < d <= today for d in changes)):
            errors[day] = "份额变更口径不可比"
        elif day != today and day not in daily:
            errors[day] = "冻结日线缺失或原价与前复权价不可比"
    try:
        async with asyncio.timeout(min(60, sources.settings.daily.timeout_seconds)):
            for day in [today, *reversed(days)]:
                if day in errors:
                    continue
                try:
                    if day == today:
                        current = await _current_ticks(storage, sources, evidence, feed, refresh)
                        continue
                    record = None if refresh else cache.load(day)
                    if record is None:
                        summary = await sources.fetch_tdx_ticks(symbol, day, feed=feed)
                        record = {
                            "date": day,
                            "feed": feed,
                            "symbol": symbol,
                            "fetched_at": summary["fetched_at"],
                            "levels": summary["levels"],
                            "auction_shares": summary["open_auction"]["shares"]
                            + summary["close_auction"]["shares"],
                            "total_records": summary["total_records"],
                        }
                    total = sum(record["levels"].values()) + record["auction_shares"]
                    if not record["levels"] or not math.isclose(total, daily[day], rel_tol=1e-6):
                        errors[day] = "常规时段分笔与冻结日线总量不符"
                        continue
                    records[day] = record
                    cache.save(day, record, refresh=refresh)
                except (
                    OSError,
                    RuntimeError,
                    TypeError,
                    KeyError,
                    ValueError,
                    struct.error,
                ) as exc:
                    errors[day] = f"分笔不可用：{type(exc).__name__}"
    except TimeoutError:
        for day in days:
            if day not in records:
                errors.setdefault(day, "本次分笔补采超时")
    return {
        "flows": recent_flows(current, times, errors.get(today)),
        "profiles": [volume_profile(days, records, errors, n) for n in HISTORY_PERIODS],
        "tick_evidence": {
            "feed": feed,
            "source": "tdx:MacTransactionCmd",
            "previous_close": previous_close,
            "current": current,
            "fetched_at": current.get("fetched_at"),
            "records": records,
            "gaps": errors,
        },
    }
