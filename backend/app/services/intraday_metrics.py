"""手动入口与标的详情共用的盘中证据附件。"""

import asyncio
import hashlib
import json
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4

import httpx

from app.config import SHANGHAI, Settings
from app.domain.intraday import price_motion, volume_phases
from app.domain.intraday_trend import intraday_trend
from app.domain.turnover import turnover_report
from app.domain.volume_windows import historical_windows
from app.infrastructure.files import FileStorage
from app.infrastructure.minute_cache import content_hash
from app.providers.fund_shares import share_history
from app.providers.volume_price import MinuteSources
from app.providers.volume_price_supplemental import SupplementalSources
from app.schemas.intraday import IntradayReport
from app.services.historical_volume import expand_minutes, history_days
from app.services.intraday_archive import archive_day, capture_quote
from app.services.intraday_ticks import tick_metrics
from app.services.swing import SwingWindow
from app.services.volume_price import RULES, collection_profile


async def collect_metrics(
    settings: Settings,
    context: dict,
    receipt: dict,
    *,
    extended: bool,
    refresh: bool,
    live: bool,
    swing: SwingWindow | None = None,
) -> dict:
    """主文件保持不变，完整附件可复用，缺失的样本下次仍允许补取。"""
    started = perf_counter()
    storage = FileStorage(settings.research.storage_path(), settings.research.storage)
    path = Path(receipt["evidence_file"])
    raw = path.read_bytes()
    evidence = json.loads(raw)
    binding = evidence["binding"]
    symbol, day = binding["symbol"], binding["trade_date"]
    if (
        hashlib.sha256(raw).hexdigest() != receipt["evidence_sha256"]
        or context["context_version"] != binding["context_version"]
    ):
        raise ValueError("主证据或上下文校验失败")
    root = archive_day(storage, symbol, day) / "metrics"
    if not root.resolve().is_relative_to(root.parent.resolve()):
        raise ValueError("指标附件路径无效")
    days = history_days(context, day)
    profile, rule = collection_profile(RULES / "instruments" / f"{symbol}.md")
    if rule != evidence["rules"].get(f"instruments/{symbol}.md", ""):
        raise ValueError("标的规则已更新，请重新采集")
    changes = profile.get("share_basis_changes")
    if changes is not None:
        changes = [date.fromisoformat(d).isoformat() for d in changes]
    times = evidence["continuous_minutes"]
    cutoff = datetime.fromisoformat(binding["cutoff"])
    sessions = context["calendar"]["sessions"]
    ranges = swing.ranges if swing else {}
    if swing and (not extended or day not in ranges or ranges[day][-1] != times[-1]):
        raise ValueError("波段与当前指标采集窗口不符")
    first = min([*days, *ranges, day])
    calendar = sessions[max(0, sessions.index(first) - 1) : sessions.index(day) + 1]
    identity = {
        "format": "intraday-metrics-v4" if extended else "intraday-metrics-v2",
        "extended": extended,
        "sessions": days,
        "evidence_sha256": receipt["evidence_sha256"],
        "binding": binding,
    }
    if extended:
        identity["calendar"] = calendar
        if swing:
            identity.update(swing_start=swing.start, confirmed_at=swing.confirmed_at)
    key = content_hash(identity)
    collected = datetime.now(SHANGHAI)
    cache = storage.directory / "volume-price-cache"
    index = cache / f"{key}.json"
    requests: Counter[str] = Counter()
    quote_gap = None
    async with storage.lock(cache / f"{key}.lock"):
        timeout = settings.research.data.sources.eastmoney.timeout_seconds
        async with httpx.AsyncClient(
            timeout=timeout,
            headers={"Referer": "https://quote.eastmoney.com/", "User-Agent": "Mozilla/5.0"},
        ) as client:
            minutes = MinuteSources(settings.research.data, client, storage, refresh=refresh)
            ticks = SupplementalSources(settings.research.data, client)
            if extended and live and day == datetime.now(SHANGHAI).date().isoformat():
                requests["quote_http"] += 1
                quote_gap = await capture_quote(storage, ticks, symbol, day)
            cached = not refresh and index.is_file()
            if cached:
                pointer = storage.read_json(index)
                out = root / str(UUID(pointer["id"])) / "evidence.json"
                payload = storage.read_json(out)
                if content_hash(payload) != pointer["sha256"] or payload["identity"] != identity:
                    raise ValueError("盘中附件校验失败")
                report = payload["report"]
            else:
                metrics = {}
                if extended:
                    async with asyncio.TaskGroup() as tasks:
                        history = tasks.create_task(
                            expand_minutes(minutes, evidence, days, changes, swing=ranges)
                        )
                        shares = tasks.create_task(
                            share_history(storage, client, symbol, calendar[:-1], requests, refresh)
                        )
                        detail = tasks.create_task(
                            tick_metrics(storage, ticks, evidence, days, changes, refresh)
                        )
                    data = history.result()
                    metrics = detail.result()
                else:
                    data = await expand_minutes(minutes, evidence, days, changes)
                requests.update(minutes.requests)
                requests.update(ticks.requests)
                windows = historical_windows(data, day, days, times)
                gaps = []
                # 前窗不足是由截止时点决定的，重试不会增加可用分钟。
                cacheable = all(w["status"] != "partial" for w in windows.values())
                if not cacheable:
                    gaps.append("部分历史同窗待核实")
                if any(w["status"] == "insufficient_minutes" for w in windows.values()):
                    gaps.append("当前半场尚未形成全部滚动窗口")
                if extended:
                    series = shares.result()
                    turnover = turnover_report(
                        data,
                        windows,
                        series,
                        calendar,
                        changes,
                        ranges,
                        swing.confirmed_at if swing else None,
                    )
                    metrics["turnover"] = turnover
                    if series.gaps:
                        cacheable = False
                        gaps.append("部分交易日基金份额未取得或未能刷新")
                    as_of = turnover["as_of"]
                    if as_of["windows"]["since_open"]["status"] != "ready":
                        gaps.append("累计换手率或历史同窗缺少当时可核实的证据")
                    if ranges:
                        if as_of["swing"]["gaps"]:
                            gaps.append("波段换手率存在逐日缺口")
                        if turnover["retrospective"]["swing"]["gaps"]:
                            cacheable = False
                    previous = days[-1] if days else None
                    trend = intraday_trend(data, day, previous, times, metrics["tick_evidence"])
                    metrics["trend"] = trend
                    periods = trend["periods"]
                    for flow in metrics["flows"]:
                        period = periods[flow["end"]]
                        if period.get("flow_gap"):
                            flow.clear()
                            flow.update(
                                start=period["start"],
                                end=period["end"],
                                reason=period["flow_gap"],
                            )
                    if trend["previous_gap"]:
                        gaps.append(trend["previous_gap"])
                    if any(p.get("flow_gap") for p in periods.values()):
                        gaps.append("部分时段分笔覆盖不足")
                        cacheable = False
                    if any(p.get("flow_gap") for p in trend["path"]):
                        gaps.append("部分分钟主动成交待核实")
                        cacheable = False
                    if any(p.get("buy_gap") or p.get("sell_gap") for p in periods.values()):
                        gaps.append("部分时段推动能力待核实")
                    if any(p.get("price_gap") or p.get("volume_gap") for p in periods.values()):
                        gaps.append("部分时段量价资料不足")
                        cacheable = False
                    if len(metrics["flows"]) < 3 or any(f.get("reason") for f in metrics["flows"]):
                        gaps.append("最近三段主动成交未全部覆盖")
                    if any("poc_price" not in p for p in metrics["profiles"]):
                        gaps.append("历史分价样本不足或不可比")
                        cacheable = False
                    metrics["motion"] = price_motion(data, day, times)
                    metrics["phases"] = volume_phases(data, day, days[-1] if days else None, times)
                    if any(p.get("reason") for p in metrics["phases"]):
                        gaps.append("连续量能存在窗口缺口")
                    if any(
                        m.get("reason")
                        or (m["minutes"] * 2 <= trend["half_minutes"] and m.get("acceleration_gap"))
                        for m in metrics["motion"]
                    ):
                        gaps.append("部分价格变化指标暂不可用")
                identifier = str(uuid4())
                report = {
                    "symbol": symbol,
                    "trade_date": day,
                    "cutoff": times[-1],
                    "generated_at": datetime.now(SHANGHAI).isoformat(),
                    "evidence_mode": "事后重建"
                    if collected > cutoff + timedelta(minutes=1)
                    else evidence["evidence_mode"],
                    "request_id": evidence["request_id"],
                    "context_version": binding["context_version"],
                    "source": data["source"] or "标的分钟不可用",
                    "status": "partial" if gaps else "ready",
                    "gaps": gaps,
                    "windows": windows,
                    **{k: v for k, v in metrics.items() if k != "tick_evidence"},
                }
                payload = {
                    "identity": identity,
                    "report": report,
                    "continuous_minutes": times,
                    "minutes": data,
                    "tick_evidence": metrics.get("tick_evidence"),
                    "source_attempts": dict(requests),
                }
                out = root / identifier / "evidence.json"
                out.parent.mkdir(parents=True)
                storage.write_json(out, payload)
                if extended:
                    public = IntradayReport.model_validate(report).model_dump(mode="json")
                    storage.write_json(
                        out.with_name("report.json"),
                        {"report": public, "sha256": content_hash(public)},
                    )
                if cacheable:
                    storage.write_json(index, {"id": identifier, "sha256": content_hash(payload)})
    receipt["request_counts"] = dict(Counter(receipt["request_counts"]) + requests)
    receipt["external_requests"] += sum(v for k, v in requests.items() if k != "tdx_connect")
    receipt["collection_seconds"] += round(perf_counter() - started, 4)
    receipt["results"]["historical_volume"] = report["windows"]
    receipt["metrics"] = {
        "evidence_file": str(out),
        "evidence_sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
        "status": report["status"],
        "cache_hit": cached,
        "request_counts": dict(requests),
        "quote_gap": quote_gap,
        **{k: v for k, v in report.items() if k != "windows"},
    }
    return report
