"""按次采集 ETF 分钟行情，并将量价证据绑定到冻结的研究上下文。"""

import asyncio
import hashlib
import json
import re
from datetime import date, datetime, time, timedelta
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from app.config import PROJECT_ROOT, SHANGHAI, Settings
from app.domain.volume_price import (
    PRICE_TREND_FLAT_THRESHOLD_PCT,
    aligned_prices,
    classify_price_trend,
    compare_prices_since_open,
    compute_recent_windows,
    compute_session_breakdown,
    summarize,
    volume_window,
)
from app.domain.volume_windows import classify_volume_ratio
from app.infrastructure.files import FileStorage
from app.infrastructure.minute_cache import content_hash
from app.infrastructure.volume_price_archive import WindowArchive
from app.providers.volume_price import MinuteSources
from app.services.volume_price_rules import collection_profile, load_rules
from app.services.volume_price_sources import (
    benchmark_minutes,
    etf_secid,
    market_client,
    target_minutes,
)
from app.services.volume_price_supplemental import SUPPLEMENTAL_SECTIONS, collect_supplemental
from app.services.workflow import WorkflowService

# 保留现有 CLI、网页和研究脚本的导入入口。
__all__ = [
    "FORMAT",
    "PRICE_TREND_FLAT_THRESHOLD_PCT",
    "RULES",
    "SUPPLEMENTAL_SECTIONS",
    "WindowCollector",
    "aligned_prices",
    "benchmark_minutes",
    "classify_price_trend",
    "classify_volume_ratio",
    "collect_supplemental",
    "collect_window",
    "collection_profile",
    "compare_prices_since_open",
    "compute_recent_windows",
    "compute_session_breakdown",
    "etf_secid",
    "receipt",
    "select_context",
    "summarize",
    "target_minutes",
    "volume_window",
    "window_minutes",
]

RULES = PROJECT_ROOT / "strategies/analysis/volume-price"
FORMAT = "minute-collection-v3"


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


def _previous_full_day_volume(
    context: dict,
    symbol: str,
    previous_day: str | None,
    target_day: str,
    basis_changes: list[str] | None,
    *,
    storage_root: Path,
) -> float | None:
    """从冻结日线证据读取上一交易日常规时段全天成交量（统一为份），不可比或缺失时返回 None。"""
    if previous_day is None or basis_changes is None:
        return None
    if any(previous_day < event <= target_day for event in basis_changes):
        return None
    evidence_path = context.get("market_evidence_file")
    if not isinstance(evidence_path, str) or not evidence_path:
        return None
    try:
        resolved_root = storage_root.resolve()
        path = Path(evidence_path).resolve()
    except OSError:
        return None
    if not path.is_relative_to(resolved_root) or not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text())
    except OSError, ValueError:
        return None
    raw_bars = ((payload.get("daily_evidence") or {}).get(symbol) or {}).get("raw") or []
    for bar in raw_bars:
        if not isinstance(bar, dict) or bar.get("trade_date") != previous_day:
            continue
        source = str(bar.get("source") or "").lower()
        try:
            raw_vol = float(bar["volume"])
        except KeyError, TypeError, ValueError:
            return None
        if raw_vol <= 0:
            return None
        if source.startswith("tdx"):
            return raw_vol
        if source.startswith(("eastmoney", "akshare")):
            return raw_vol * 100.0
        return None
    return None


class WindowCollector:
    """一个请求的标的、观察窗口、选源规则和证据绑定。"""

    def __init__(
        self,
        settings: Settings,
        context: dict,
        symbol: str,
        day: date,
        slot: str,
        cutoff: str | None,
        *,
        now: datetime | None = None,
        for_metrics: bool = False,
    ) -> None:
        self.started = perf_counter()
        now = now or datetime.now(SHANGHAI)
        etf_secid(symbol)
        if symbol not in {item["symbol"] for item in context["research_targets"]}:
            raise ValueError("标的不在所绑定上下文的观察列表")
        stamp, times = window_minutes(day, slot, cutoff, now, symbol)
        sessions = (context.get("calendar") or {}).get("sessions", [])
        target_day = day.isoformat()
        if target_day not in sessions:
            raise ValueError("目标日不在冻结交易日历中")
        pos = sessions.index(target_day)
        self.days = sessions[max(0, pos - 1) : pos + 1]
        self.day = target_day
        self.symbol = symbol
        self.slot = slot
        self.context = context
        self.times = times
        # 集合竞价只参与收盘点和对照，不纳入连续竞价窗口。
        self.observation = [*times, "15:00"] if slot == "close" and times[-1] != "15:00" else times
        self.reconstructed = now.date() > day or now > stamp + timedelta(minutes=1)
        self.rules = load_rules(RULES, symbol, slot)
        self.settings = settings.research.data
        self.for_metrics = for_metrics
        self.storage = FileStorage(settings.research.storage_path(), settings.research.storage)
        self.binding = {
            "format": FORMAT,
            "symbol": symbol,
            "trade_date": target_day,
            "slot": slot,
            "cutoff": stamp.isoformat(),
            "history_days": self.days[:-1],
            "rule_revisions": self.rules.revisions(),
            "context_version": context["context_version"],
            "provider_settings_digest": content_hash(
                settings.research.data.sources.fingerprint_payload()
            ),
        }
        if slot == "close" and for_metrics:
            self.binding["archive"] = "by_request"
        self.archive = WindowArchive(self.storage, self.binding)

    async def collect(self, *, refresh: bool = False) -> dict:
        async with self.archive.lock():
            if not refresh:
                cached = self.archive.lookup()
                if cached is not None:
                    evidence, path = cached
                    return receipt(evidence, path, True, {}, self.started)
            evidence = await self._fetch_evidence(refresh)
            path = self.archive.save(evidence)
            return receipt(evidence, path, False, evidence["source_attempts"], self.started)

    async def _fetch_evidence(self, refresh: bool) -> dict:
        async with market_client(self.settings) as client:
            sources = MinuteSources(
                self.settings,
                client,
                self.storage,
                refresh=refresh,
                bounded=self.for_metrics,
            )
            target_result, comparison_result = await asyncio.gather(
                target_minutes(
                    sources,
                    self.symbol,
                    self.days,
                    self.times,
                    self.rules.basis_changes,
                    self.observation,
                ),
                benchmark_minutes(
                    sources,
                    self.rules.index,
                    self.rules.peers,
                    self.day,
                    self.observation,
                ),
            )
        target, summary, issues = target_result
        comparison, comparison_issues = comparison_result
        return self._build_evidence(
            target,
            summary,
            comparison,
            issues,
            comparison_issues,
            dict(sources.requests),
        )

    def _add_daily_volume(self, summary: dict, previous_day: str | None) -> None:
        previous_volume = _previous_full_day_volume(
            self.context,
            self.symbol,
            previous_day,
            self.day,
            self.rules.basis_changes,
            storage_root=self.storage.directory,
        )
        today = summary["windows"][self.day]
        current_volume = today.get("volume_shares") if "reason" not in today else None
        summary["previous_full_day_volume_shares"] = previous_volume
        summary["vs_previous_full_day_pct"] = (
            round(100.0 * current_volume / previous_volume, 2)
            if previous_volume is not None and previous_volume > 0 and current_volume is not None
            else None
        )

    def _build_evidence(
        self,
        target: dict | None,
        summary: dict | None,
        comparison: dict | None,
        issues: list[str],
        comparison_issues: list[str],
        requests: dict[str, int],
    ) -> dict:
        previous_day = self.days[-2] if len(self.days) > 1 else None
        if summary is not None:
            self._add_daily_volume(summary, previous_day)
        aligned = aligned_prices(target, comparison, self.day, self.observation)
        price_comparison = (
            compare_prices_since_open(target, self.days, self.times) if target else None
        )
        windows = (target, comparison, self.days, self.times, self.rules.basis_changes)
        recent_windows = compute_recent_windows(*windows)
        session_breakdown = compute_session_breakdown(*windows) if self.slot == "close" else None
        prices_ready = bool(
            price_comparison
            and all("reason" not in window for window in price_comparison["windows"].values())
        )
        ready = bool(
            summary
            and summary["relative_volume"] is not None
            and len(aligned) == len(self.observation)
            and prices_ready
        )
        return {
            "request_id": str(uuid4()),
            "binding": self.binding,
            "market_evidence_file": self.context["market_evidence_file"],
            "generated_at": datetime.now(SHANGHAI).isoformat(),
            "timezone": "Asia/Shanghai",
            "evidence_mode": "事后重建" if self.reconstructed else "当时采集",
            "scope": "未复权分钟线及连续竞价涨跌、振幅、量比和 VWAP。成交量为份，成交额为元。",
            "expected_minutes": self.observation,
            "continuous_minutes": self.times,
            "source_attempts": requests,
            "target": target,
            "volume_comparison": summary,
            "price_comparison": price_comparison,
            "recent_windows": recent_windows,
            "session_breakdown": session_breakdown,
            "comparison_policy": {
                "index_secid": self.rules.index,
                "allow_peer_fallback": self.rules.allow_peer_fallback,
            },
            "comparison": comparison,
            "aligned": aligned,
            "return_basis": "各自首个完整分钟开盘价",
            "data_gate": {
                "status": "ready" if ready else "partial",
                "scope": "分钟采集、同源量比和同窗对齐",
                "calendar_source": self.context["calendar"].get("source"),
                "bound_context_generated_at": self.context.get("generated_at"),
                "previous_session": previous_day,
                "adjustment": "raw",
                "target_gaps": issues,
                "comparison_gaps": comparison_issues,
            },
            "rules": self.rules.texts,
        }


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
    for_metrics: bool = False,
) -> dict:
    """按次绑定配置与上下文，保留既有 CLI 和 API 的调用契约。"""
    collector = WindowCollector(
        settings,
        context,
        symbol,
        day,
        slot,
        cutoff,
        now=now,
        for_metrics=for_metrics,
    )
    return await collector.collect(refresh=refresh)


def receipt(
    evidence: dict, path: Path, cached: bool, requests: dict[str, int], started: float
) -> dict:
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
            "relative_volume_label": summary.get("relative_volume_label"),
            "previous_full_day_volume_shares": summary.get("previous_full_day_volume_shares"),
            "vs_previous_full_day_pct": summary.get("vs_previous_full_day_pct"),
            "price_comparison": evidence.get("price_comparison"),
            "recent_windows": evidence.get("recent_windows"),
            "session_breakdown": evidence.get("session_breakdown"),
            "comparison": comparison["secid"] if comparison else None,
            "comparison_kind": comparison["kind"] if comparison else None,
            "aligned_minutes": len(evidence["aligned"]),
            "aligned_last": evidence["aligned"][-1] if evidence["aligned"] else None,
        },
    }
