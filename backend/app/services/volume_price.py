"""按次冻结一个 ETF、一个连续竞价观察窗口的量价证据。"""

import asyncio
import hashlib
import json
import re
import tomllib
from datetime import date, datetime, time, timedelta
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4

import httpx

from app.config import PROJECT_ROOT, SHANGHAI, Settings
from app.infrastructure.files import FileStorage
from app.infrastructure.minute_cache import content_hash
from app.providers.volume_price import MinuteSources
from app.services.workflow import WorkflowService

RULES = PROJECT_ROOT / "strategies/analysis/volume-price"
FORMAT = "minute-collection-v2"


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


def collection_profile(path: Path) -> tuple[dict, str]:
    if not path.is_file():
        return {}, ""
    text = path.read_text()
    match = re.search(r"^```toml\n(.*?)^```\s*$", text, re.M | re.S)
    if not match:
        return {}, text
    return tomllib.loads(match[1]), text


async def select_context(
    workflow: WorkflowService, symbol: str, cutoff: datetime, version: str | None
) -> dict:
    if version:
        context = workflow.context_bundle(version)
        if context.get("context_version") != version:
            raise ValueError("冻结文件中的上下文版本与指定版本不一致")
        return context
    # 回看已过去的窗口，选目标截止前、日线已覆盖上一交易日的最近冻结版本。
    if datetime.now(SHANGHAI) >= cutoff + timedelta(minutes=1):
        candidates = []
        day = cutoff.date().isoformat()
        for path in (workflow.storage_directory() / "contexts").glob("*.json"):
            item = json.loads(path.read_bytes())
            created = datetime.fromisoformat(item["generated_at"])
            if created > cutoff:
                continue
            sessions = (item.get("calendar") or {}).get("sessions", [])
            if day not in sessions or sessions.index(day) == 0:
                continue
            previous = sessions[sessions.index(day) - 1]
            materials = item.get("material_inventory", {}).get("materials", [])
            if any(
                m["symbol"] == symbol
                and m["state"] == "reusable"
                and m["raw"]["last_date"] == m["qfq"]["last_date"] == previous
                for m in materials
            ):
                candidates.append((created, path.stem))
        if candidates:
            selected = max(candidates)[1]
            context = workflow.context_bundle(selected)
            if context.get("context_version") != selected:
                raise ValueError("目标时点冻结文件版本不匹配")
            return context
    return await workflow.prepare_context(symbols=[symbol])


def etf_secid(symbol: str) -> str:
    if not re.fullmatch(r"[15][0-9]{5}", symbol):
        raise ValueError("仅支持沪深上市 ETF 的六位代码")
    return f"{int(symbol.startswith('5'))}.{symbol}"


def volume_window(data: dict, day: str, times: list[str]) -> dict:
    rows = data["sessions"].get(day, {})
    missing = [t for t in times if t not in rows]
    auction = data["auctions"].get(day)
    if missing or auction is None:
        return {"missing": missing, "reason": "分钟不齐" if missing else "开盘竞价待核实"}
    volume = sum(rows[t]["volume"] for t in times)
    amount = sum(rows[t]["amount"] for t in times)
    positive = sum(rows[t]["volume"] > 0 for t in times)
    if data["source"].startswith("tdx:"):
        volume -= auction["volume"]
        amount -= auction["amount"]
        if rows["09:31"]["volume"] <= auction["volume"]:
            positive -= 1
    if positive < 2 or positive * 2 < len(times) or volume <= 0 or amount <= 0:
        return {"reason": "窗口成交充分性待核实", "positive_minutes": positive}
    return {
        "volume_shares": volume,
        "amount_cny": amount,
        "positive_minutes": positive,
        "zero_minutes": len(times) - positive,
        "vwap": amount / volume,
    }


def summarize(
    data: dict, days: list[str], times: list[str], basis_changes: list[str] | None
) -> dict:
    target = days[-1]
    previous = days[-2] if len(days) > 1 else None
    windows = {day: volume_window(data, day, times) for day in days[-2:]}
    reference = None
    if previous is not None:
        prior_window = windows[previous]
        if basis_changes is None:
            prior_window["reason"] = "标的资料未登记份额变更口径"
        elif any(previous < event <= target for event in basis_changes):
            prior_window["reason"] = "与上一交易日跨份额变更，成交量口径待核实"
        if "reason" not in prior_window:
            reference = prior_window["volume_shares"]
    today = windows[target]
    ratio = (
        today["volume_shares"] / reference
        if reference is not None and "reason" not in today
        else None
    )
    return {
        "windows": windows,
        "previous_volume_shares": reference,
        "relative_volume": ratio,
    }


def compare_prices_since_open(data: dict, days: list[str], times: list[str]) -> dict:
    """按两日各自开盘价比较同窗连续竞价涨跌与振幅。"""
    windows = {}
    for day in days:
        rows = data["sessions"].get(day, {})
        missing = [minute for minute in times if minute not in rows]
        if missing:
            windows[day] = {"missing": missing, "reason": "价格分钟不齐"}
            continue
        opening = rows[times[0]]["open"]
        close = rows[times[-1]]["close"]
        high = max(rows[minute]["high"] for minute in times)
        low = min(rows[minute]["low"] for minute in times)
        windows[day] = {
            "open": opening,
            "close": close,
            "high": high,
            "low": low,
            "return_pct": round(100 * (close - opening) / opening, 6),
            "range_pct": round(100 * (high - low) / opening, 6),
        }

    result = {
        "first_minute": times[0],
        "last_minute": times[-1],
        "windows": windows,
        "return_delta_pp": None,
        "range_delta_pp": None,
    }
    if len(days) == 2 and all("reason" not in window for window in windows.values()):
        previous = windows[days[0]]
        current = windows[days[1]]
        result["return_delta_pp"] = round(current["return_pct"] - previous["return_pct"], 6)
        result["range_delta_pp"] = round(current["range_pct"] - previous["range_pct"], 6)
    return result


async def target_minutes(
    sources: MinuteSources,
    symbol: str,
    days: list[str],
    times: list[str],
    basis_changes: list[str] | None,
    observation: list[str],
) -> tuple[dict | None, dict | None, list[str]]:
    errors = []
    candidates = []
    for provider in ("eastmoney", "tdx"):
        try:
            if provider == "eastmoney":
                data = await sources.eastmoney(etf_secid(symbol), days, observation, trends=True)
            else:
                data = await sources.tdx(symbol, days, observation)
            summary = summarize(data, days, times, basis_changes)
            candidates.append((data, summary))
            if (
                summary["relative_volume"] is not None
                and observation[-1] in data["sessions"][days[-1]]
            ):
                return data, summary, errors
            errors.append(f"{provider}：完整同源窗口不足")
        except (OSError, httpx.HTTPError, RuntimeError, ValueError) as exc:
            errors.append(f"{provider}：{exc}")
    if not any(all(t in data["sessions"][days[-1]] for t in observation) for data, _ in candidates):
        try:
            data = await sources.eastmoney(etf_secid(symbol), days, observation, trends=False)
            # kline 的首分钟可能合并竞价，单独保留 OHLC，量比留待核实。
            data["auctions"] = {}
            candidates.append((data, summarize(data, days, times, basis_changes)))
        except (OSError, httpx.HTTPError, RuntimeError, ValueError) as exc:
            errors.append(f"东财分钟 K 线：{exc}")
    if not candidates:
        return None, None, errors
    data, summary = max(
        candidates,
        key=lambda pair: (
            "reason" not in pair[1]["windows"][days[-1]],
            len(pair[0]["sessions"].get(days[-1], {})),
            pair[1]["previous_volume_shares"] is not None,
        ),
    )
    return data, summary, errors


async def benchmark_minutes(
    sources: MinuteSources, index: str | None, peers: list[str], day: str, times: list[str]
) -> tuple[dict | None, list[str]]:
    errors = [] if index else ["缺少已核实的指数行情映射"]
    for secid in ([index] if index else []) + peers:
        try:
            data = await sources.eastmoney(secid, [day], times, trends=False)
            rows = data["sessions"][day]
            missing = [minute for minute in times if minute not in rows]
            if missing:
                raise ValueError(
                    f"对照分钟覆盖不完整，缺 {len(missing)} 分钟，首个缺口 {missing[0]}"
                )
            # 对照指数与 ETF 的量额单位可不同。只保留核实的对照价格。
            prices = {t: {k: rows[t][k] for k in ("open", "close", "high", "low")} for t in times}
            return {
                "kind": "index" if secid == index else "peer_etf",
                "secid": secid,
                "source": data["source"],
                "fetched_at": data["fetched_at"],
                "prices": prices,
            }, errors
        except (OSError, httpx.HTTPError, RuntimeError, ValueError) as exc:
            errors.append(f"{secid}：{exc}")
    return None, errors


def aligned_prices(
    target: dict | None, comparison: dict | None, day: str, times: list[str]
) -> list[dict]:
    if not target or not comparison:
        return []
    rows = target["sessions"][day]
    peer = comparison["prices"]
    if times[0] not in rows:
        return []
    base, peer_base = rows[times[0]]["open"], peer[times[0]]["open"]
    return [
        {
            "minute_end": t,
            "etf": rows[t]["close"],
            "comparison": peer[t]["close"],
            "etf_return_pct": round(100 * (rows[t]["close"] / base - 1), 6),
            "comparison_return_pct": round(100 * (peer[t]["close"] / peer_base - 1), 6),
        }
        for t in times
        if t in rows and t in peer
    ]


async def collect_window(
    settings: Settings,
    context: dict,
    symbol: str,
    day: date,
    slot: str,
    cutoff: str | None,
    refresh: bool = False,
    *,
    now: datetime | None = None,
) -> dict:
    started = perf_counter()
    now = now or datetime.now(SHANGHAI)
    etf_secid(symbol)
    if symbol not in {x["symbol"] for x in context["research_targets"]}:
        raise ValueError("标的不在所绑定上下文的观察列表")
    stamp, times = window_minutes(day, slot, cutoff, now, symbol)
    observation = [*times, "15:00"] if slot == "close" and times[-1] != "15:00" else times
    sessions = (context.get("calendar") or {}).get("sessions", [])
    target_day = day.isoformat()
    if target_day not in sessions:
        raise ValueError("目标日不在冻结交易日历中")
    pos = sessions.index(target_day)
    days = sessions[max(0, pos - 1) : pos + 1]
    profile, instrument_rule = collection_profile(RULES / "instruments" / f"{symbol}.md")
    index_code = profile.get("index_code")
    allow_peer_fallback = profile.get("allow_peer_fallback", True)
    if not isinstance(allow_peer_fallback, bool):
        raise ValueError("标的资料的 allow_peer_fallback 须为布尔值")
    index, peers = None, []
    rules = {}
    if instrument_rule:
        rules[f"instruments/{symbol}.md"] = instrument_rule
    if index_code is not None:
        if not isinstance(index_code, str) or not re.fullmatch(r"[0-9]{6}", index_code):
            raise ValueError("标的资料中的指数代码无效")
        sector, index_rule = collection_profile(RULES / "sectors" / f"{index_code}.md")
        if index_rule:
            rules[f"sectors/{index_code}.md"] = index_rule
        index = sector.get("eastmoney_secid")
        if index is not None and (
            not isinstance(index, str) or not re.fullmatch(r"[0-9]+\." + index_code, index)
        ):
            raise ValueError("指数行情标识与标的映射不一致")
        if allow_peer_fallback:
            peers = [etf_secid(s) for s in sector.get("peer_etfs", []) if s != symbol]
    changes = profile.get("share_basis_changes")
    if changes is not None:
        changes = [date.fromisoformat(s).isoformat() for s in changes]
    for name in (
        "README.md",
        "market-data.md",
        "analysis.md",
        "templates/output.md",
        f"templates/{slot}.md",
    ):
        rules[name] = (RULES / name).read_text()
    hashes = {n: hashlib.sha256(t.encode()).hexdigest() for n, t in rules.items()}
    binding = dict(
        format=FORMAT,
        symbol=symbol,
        trade_date=target_day,
        slot=slot,
        cutoff=stamp.isoformat(),
        history_days=days[:-1],
        rule_revisions=hashes,
        context_version=context["context_version"],
        provider_settings_digest=content_hash(
            settings.research.data.sources.model_dump(mode="json")
        ),
    )
    key = content_hash(binding)
    directory = settings.research.storage_path()
    storage = FileStorage(directory, settings.research.storage)
    cache = directory / "volume-price-cache"
    records = directory.parent / "volume-price" / symbol / target_day
    # All file components above are validated codes, dates or fixed names.
    if not cache.resolve().is_relative_to(directory) or not records.resolve().is_relative_to(
        directory.parent
    ):
        raise ValueError("量价证据或缓存路径超出配置的研究目录")
    index_path = cache / f"{key}.json"
    async with storage.lock(cache / f"{key}.lock"):
        if not refresh and index_path.is_file():
            pointer = storage.read_json(index_path)
            identifier = str(UUID(pointer["request_id"]))
            path = records / identifier / "evidence.json"
            if path.is_file():
                evidence = storage.read_json(path)
                if (
                    content_hash(evidence) != pointer["sha256"]
                    or evidence["binding"] != binding
                    or evidence["request_id"] != identifier
                ):
                    raise ValueError("量价冻结文件校验失败")
                return receipt(evidence, path, True, {}, started)

        timeout = settings.research.data.sources.eastmoney.timeout_seconds
        async with httpx.AsyncClient(
            timeout=timeout,
            headers={"Referer": "https://quote.eastmoney.com/", "User-Agent": "Mozilla/5.0"},
        ) as client:
            sources = MinuteSources(settings.research.data, client, storage, refresh=refresh)
            (target, summary, issues), (comparison, comparison_issues) = await asyncio.gather(
                target_minutes(sources, symbol, days, times, changes, observation),
                benchmark_minutes(sources, index, peers, target_day, observation),
            )
        aligned = aligned_prices(target, comparison, target_day, observation)
        ready = bool(
            summary and summary["relative_volume"] is not None and len(aligned) == len(observation)
        )
        evidence = {
            "request_id": str(uuid4()),
            "binding": binding,
            "market_evidence_file": context["market_evidence_file"],
            "generated_at": datetime.now(SHANGHAI).isoformat(),
            "timezone": "Asia/Shanghai",
            "evidence_mode": "事后重建"
            if now.date() > day or now > stamp + timedelta(minutes=1)
            else "当时采集",
            "scope": "未复权分钟线及连续竞价涨跌、振幅、量比和 VWAP。成交量为份，成交额为元。",
            "expected_minutes": observation,
            "continuous_minutes": times,
            "source_attempts": dict(sources.requests),
            "target": target,
            "volume_comparison": summary,
            "price_comparison": compare_prices_since_open(target, days, times) if target else None,
            "comparison_policy": {
                "index_secid": index,
                "allow_peer_fallback": allow_peer_fallback,
            },
            "comparison": comparison,
            "aligned": aligned,
            "return_basis": "各自首个完整分钟开盘价",
            "data_gate": {
                "status": "ready" if ready else "partial",
                "scope": "分钟采集、同源量比和同窗对齐",
                "calendar_source": context["calendar"].get("source"),
                "bound_context_generated_at": context.get("generated_at"),
                "previous_session": days[-2] if len(days) >= 2 else None,
                "adjustment": "raw",
                "target_gaps": issues,
                "comparison_gaps": comparison_issues,
            },
            "rules": rules,
        }
        path = records / evidence["request_id"] / "evidence.json"
        path.parent.mkdir(parents=True, exist_ok=False)
        storage.write_json(path, evidence)
        if ready:
            storage.write_json(
                index_path, {"request_id": evidence["request_id"], "sha256": content_hash(evidence)}
            )
        return receipt(evidence, path, False, sources.requests, started)


def receipt(evidence, path, cached, requests, started):
    day = evidence["binding"]["trade_date"]
    summary = evidence["volume_comparison"] or {}
    previous = evidence["data_gate"]["previous_session"]
    target = evidence["target"]
    rows = target["sessions"][day] if target else {}
    comparison = evidence["comparison"]
    return {
        "evidence_file": str(path),
        "request_id": evidence["request_id"],
        "evidence_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "context_version": evidence["binding"]["context_version"],
        "cutoff": evidence["binding"]["cutoff"],
        "status": evidence["data_gate"]["status"],
        "data_gate": evidence["data_gate"],
        "cache_hit": cached,
        "request_counts": dict(requests),
        "external_requests": sum(v for k, v in requests.items() if k != "tdx_connect"),
        "collection_seconds": round(perf_counter() - started, 4),
        "results": {
            "source": target["source"] if target else None,
            "minutes": len(rows),
            "last_available_minute": max(rows) if rows else None,
            "close": rows.get(evidence["expected_minutes"][-1], {}).get("close"),
            "target_window": summary.get("windows", {}).get(day),
            "previous_session": previous,
            "previous_window": summary.get("windows", {}).get(previous),
            "previous_volume_shares": summary.get("previous_volume_shares"),
            "relative_volume": summary.get("relative_volume"),
            "price_comparison": evidence.get("price_comparison"),
            "comparison": comparison["secid"] if comparison else None,
            "comparison_kind": comparison["kind"] if comparison else None,
            "aligned_minutes": len(evidence["aligned"]),
            "aligned_last": evidence["aligned"][-1] if evidence["aligned"] else None,
        },
    }
