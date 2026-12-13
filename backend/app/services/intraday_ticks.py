"""同节点分笔按日复用，保留历史日分价份数以便跨日重算。"""

import asyncio
import hashlib
import math
import struct
from collections import Counter
from datetime import date
from pathlib import Path

from app.domain.intraday import flow_ranges
from app.domain.volume_windows import HISTORY_PERIODS
from app.infrastructure.files import FileStorage
from app.infrastructure.minute_cache import content_hash
from app.providers.volume_price_supplemental import (
    SupplementalSources,
    _summarize_price_distribution,
)


def _daily_volumes(storage: FileStorage, evidence: dict, days: list[str]) -> dict[str, float]:
    path = Path(evidence["market_evidence_file"]).resolve()
    if not path.is_relative_to(storage.directory) or not path.is_file():
        return {}
    symbol = evidence["binding"]["symbol"]
    bars = storage.read_json(path)["daily_evidence"][symbol]
    qfq = {b["trade_date"]: b for b in bars["qfq"] if b["trade_date"] in days}
    result = {}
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
        if source.startswith("tdx"):
            result[day] = float(raw["volume"])
        elif source.startswith(("eastmoney", "akshare")):
            result[day] = float(raw["volume"]) * 100
    return result


def _profile(days: list[str], records: dict, errors: dict, size: int) -> dict:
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
        result.update(_summarize_price_distribution(dict(shares)) or {})
    return result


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
    ranges = flow_ranges(times)
    server = sources.settings.sources.tdx.servers[0]
    feed = hashlib.sha256(f"{server.host}:{server.port}".encode()).hexdigest()[:16]
    base = storage.directory / "volume-price-cache" / "distribution-v1" / feed / symbol
    if not base.resolve().is_relative_to(storage.directory):
        raise ValueError("分笔缓存路径无效")
    try:
        daily = _daily_volumes(storage, evidence, days)
    except KeyError, TypeError, ValueError, OSError:
        daily = {}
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
                if day in errors or (day == today and not ranges):
                    continue
                path = base / f"{day}.json"
                try:
                    if day == today:
                        current = await sources.fetch_tdx_ticks(
                            symbol,
                            day,
                            cutoff_time=times[-1] + ":00",
                            recent_windows=ranges,
                            feed=feed,
                        )
                        continue
                    if not refresh and path.is_file():
                        envelope = storage.read_json(path)
                        record = envelope["record"]
                        if content_hash(record) != envelope["sha256"] or (
                            record["symbol"],
                            record["date"],
                            record["feed"],
                        ) != (symbol, day, feed):
                            raise ValueError("分笔缓存校验失败")
                    else:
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
                    if refresh or not path.is_file():
                        storage.write_json(path, {"record": record, "sha256": content_hash(record)})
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
    flows = []
    for key, (start, end) in ranges.items():
        flow = current.get("by_recent_window", {}).get(key, {})
        item = {"start": start, "end": end}
        if not flow or not flow["total_shares"] or current["last_tick"][:5] < end:
            item["reason"] = errors.get(today, "分笔覆盖不足")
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
    return {
        "flows": flows,
        "profiles": [_profile(days, records, errors, n) for n in HISTORY_PERIODS],
        "tick_evidence": {
            "feed": feed,
            "source": "tdx:MacTransactionCmd",
            "fetched_at": current.get("fetched_at"),
            "records": records,
            "gaps": errors,
        },
    }
