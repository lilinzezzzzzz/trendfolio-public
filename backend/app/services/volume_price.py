"""按次采集 ETF 分钟行情，并将量价证据绑定到冻结的研究上下文。"""

import asyncio
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from time import perf_counter
from typing import Literal
from uuid import uuid4

from app.config import SHANGHAI, Settings
from app.domain import trading_windows
from app.domain import volume_price as calculations
from app.infrastructure.files import FileStorage
from app.infrastructure.volume_price import rules
from app.infrastructure.volume_price.archive import WindowArchive, daily_evidence
from app.providers.volume_price import MinuteSources, etf_secid, market_client
from app.services.volume_price_sources import benchmark_minutes, target_minutes
from app.utils.hashing import file_sha256, json_sha256

FORMAT = "minute-collection-v4"


@dataclass(frozen=True, kw_only=True)
class VolumeRequest:
    symbol: str
    day: date
    slot: Literal["intraday", "midday", "close"]
    cutoff: str | None = None
    refresh: bool = False
    context_version: str | None = None
    swing_start: str | None = None
    swing_confirmed_at: str | None = None
    intraday_metrics: bool = False
    historical_volume: bool = False
    supplemental: bool = False
    now: datetime = field(default_factory=lambda: datetime.now(SHANGHAI))
    stamp: datetime = field(init=False)
    times: tuple[str, ...] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        # CLI 在打开数据库之前校验，跨分钟后采集仍以此刻为准。
        etf_secid(self.symbol)
        stamp, times = trading_windows.window_minutes(
            self.day,
            self.slot,
            self.cutoff,
            self.now,
            self.symbol,
        )
        object.__setattr__(self, "stamp", stamp)
        object.__setattr__(self, "times", tuple(times))

    @property
    def extended(self) -> bool:
        return self.intraday_metrics or self.swing_start is not None

    @property
    def for_metrics(self) -> bool:
        return self.historical_volume or self.extended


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
    payload = daily_evidence(context, storage_root)
    if payload is None:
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
        request: VolumeRequest,
    ) -> None:
        self.started = perf_counter()
        symbol, slot, day = request.symbol, request.slot, request.day
        stamp, times = request.stamp, list(request.times)
        if symbol not in {item["symbol"] for item in context["research_targets"]}:
            raise ValueError("标的不在所绑定上下文的观察列表")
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
        self.reconstructed = request.now.date() > day or request.now > stamp + timedelta(minutes=1)
        self.refresh = request.refresh
        self.rules = rules.load_rules(rules.RULES, symbol, slot)
        self.settings = settings.research.data
        self.for_metrics = request.for_metrics
        self.storage = FileStorage(settings.research.storage_path(), settings.research.storage)
        self.collection_rules = self.rules.collection_inputs()
        provider_digest = json_sha256(self.settings.sources.fingerprint_payload())
        collection_version = json_sha256(
            {
                "format": FORMAT,
                "provider_settings_digest": provider_digest,
                "collection_rules": self.collection_rules,
            }
        )
        self.binding = {
            "format": FORMAT,
            "symbol": symbol,
            "trade_date": target_day,
            "slot": slot,
            "cutoff": stamp.isoformat(),
            "history_days": self.days[:-1],
            "collection_version": collection_version,
            "context_version": context["context_version"],
            "provider_settings_digest": provider_digest,
        }
        if slot == "close" and self.for_metrics:
            self.binding["archive"] = "by_request"
        self.archive = WindowArchive(self.storage, self.binding)

    async def collect(self) -> dict:
        async with self.archive.lock():
            cached = None if self.refresh else self.archive.lookup()
            if cached is None:
                evidence = await self._fetch_evidence()
                path = self.archive.save(evidence)
                requests = evidence["source_attempts"]
            else:
                evidence, path = cached
                requests = {}
            result = receipt(evidence, path, cached is not None, requests, self.started)
            result["rule_snapshot"] = self.archive.freeze_rules(
                self.rules, result["request_id"], result["evidence_sha256"]
            )
            return result

    async def _fetch_evidence(self) -> dict:
        async with market_client(self.settings) as client:
            sources = MinuteSources(
                self.settings,
                client,
                self.storage,
                refresh=self.refresh,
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
        aligned = calculations.aligned_prices(target, comparison, self.day, self.observation)
        price_comparison = (
            calculations.compare_prices_since_open(target, self.days, self.times)
            if target
            else None
        )
        windows = (target, comparison, self.days, self.times, self.rules.basis_changes)
        recent_windows = calculations.compute_recent_windows(*windows)
        session_breakdown = (
            calculations.compute_session_breakdown(*windows) if self.slot == "close" else None
        )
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
            "collection_rules": self.collection_rules,
        }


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
        "evidence_sha256": file_sha256(path),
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
