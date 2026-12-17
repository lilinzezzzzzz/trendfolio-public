"""以主证据为边界采集分笔、分档资金、快照与日终披露。"""

import asyncio
import hashlib
import re
from collections.abc import Awaitable
from datetime import datetime, timedelta
from pathlib import Path

import httpx

from app.config import SHANGHAI, Settings
from app.infrastructure.files import FileStorage
from app.providers.volume_price_supplemental import SupplementalSources
from app.services.volume_price_sources import etf_secid, market_client

SUPPLEMENTAL_SECTIONS = (
    "tdx_ticks",
    "order_flow_intraday",
    "order_flow_daily",
    "quote_snapshot",
    "exchange_disclosures",
)


def _apply_quote_snapshot_gate(
    snapshot: dict,
    *,
    trade_date: str,
    slot: str,
    cutoff_iso: str,
    tolerance_seconds: int = 120,
) -> tuple[dict, str | None]:
    parsed = snapshot.get("parsed")
    quote_time = str((parsed or {}).get("quote_time") or "").strip()
    if not re.fullmatch(r"\d{14}", quote_time):
        reason = f"quote_snapshot：报价时间戳缺失或格式无效（{quote_time or '空'}）"
    else:
        quote_dt = datetime.strptime(quote_time, "%Y%m%d%H%M%S").replace(tzinfo=SHANGHAI)
        cutoff_dt = datetime.fromisoformat(cutoff_iso)
        if quote_dt.date().isoformat() != trade_date:
            quote_day = quote_dt.date().isoformat()
            reason = f"quote_snapshot：实时快照日期 {quote_day} 与目标交易日 {trade_date} 不符"
        elif slot != "close" and quote_dt > cutoff_dt + timedelta(seconds=tolerance_seconds):
            reason = (
                f"quote_snapshot：实时快照时点 {quote_dt.isoformat()} 晚于目标截止 {cutoff_iso}"
            )
        else:
            return snapshot, None
    return {
        "status": "after_cutoff",
        "source": snapshot.get("source"),
        "fetched_at": snapshot.get("fetched_at"),
        "quote_time": quote_time or None,
        "cutoff": cutoff_iso,
        "reason": reason,
    }, reason


def _ready_ranges(section: dict | None, field: str) -> dict[str, tuple[str, str]]:
    windows = section.get(field) if isinstance(section, dict) else None
    if not isinstance(windows, dict):
        return {}
    ranges: dict[str, tuple[str, str]] = {}
    for key, item in windows.items():
        if (
            isinstance(item, dict)
            and item.get("status") == "ready"
            and isinstance(item.get("start_minute"), str)
            and isinstance(item.get("end_minute"), str)
        ):
            ranges[key] = (item["start_minute"], item["end_minute"])
    return ranges


def _order_flow_window_deltas(
    klines: list[str],
    window_ranges: dict[str, tuple[str, str]],
    continuous_minutes: list[str],
) -> dict[str, dict[str, object]]:
    by_minute: dict[str, tuple[float, float, float, float, float]] = {}
    for line in klines:
        parts = str(line).split(",")
        if len(parts) < 6 or " " not in parts[0]:
            continue
        minute = parts[0].split(" ", 1)[1]
        try:
            values = tuple(float(parts[i]) for i in range(1, 6))
        except ValueError:
            continue
        by_minute[minute] = values

    minute_index = {minute: idx for idx, minute in enumerate(continuous_minutes)}
    deltas: dict[str, dict[str, object]] = {}
    for key, (start_m, end_m) in window_ranges.items():
        if end_m not in by_minute:
            deltas[key] = {
                "status": "unavailable",
                "start_minute": start_m,
                "end_minute": end_m,
                "reason": f"缺少截止分钟 {end_m} 资金流记录",
            }
            continue
        baseline_minute: str | None = None
        if start_m == "09:31":
            base = (0.0, 0.0, 0.0, 0.0, 0.0)
        else:
            idx = minute_index.get(start_m)
            if idx is None or idx == 0:
                deltas[key] = {
                    "status": "unavailable",
                    "start_minute": start_m,
                    "end_minute": end_m,
                    "reason": "缺少窗口前序基准分钟",
                }
                continue
            baseline_minute = continuous_minutes[idx - 1]
            if baseline_minute not in by_minute:
                deltas[key] = {
                    "status": "unavailable",
                    "start_minute": start_m,
                    "end_minute": end_m,
                    "baseline_minute": baseline_minute,
                    "reason": f"缺少基准分钟 {baseline_minute} 资金流记录",
                }
                continue
            base = by_minute[baseline_minute]
        end_vals = by_minute[end_m]
        deltas[key] = {
            "status": "ready",
            "start_minute": start_m,
            "end_minute": end_m,
            "baseline_minute": baseline_minute,
            "main_cny": round(end_vals[0] - base[0], 2),
            "small_cny": round(end_vals[1] - base[1], 2),
            "mid_cny": round(end_vals[2] - base[2], 2),
            "large_cny": round(end_vals[3] - base[3], 2),
            "super_cny": round(end_vals[4] - base[4], 2),
        }
    return deltas


def _supplemental_receipt(payload: dict, out_path: Path, *, cache_hit: bool) -> dict:
    available_sections = [
        name
        for name in SUPPLEMENTAL_SECTIONS
        if isinstance(payload.get(name), dict)
        and payload[name].get("status") not in {"unavailable", "after_cutoff"}
    ]
    gaps = list(payload.get("gaps") or [])
    receipt_data = {
        "supplemental_file": str(out_path),
        "supplemental_sha256": hashlib.sha256(out_path.read_bytes()).hexdigest(),
        "status": "ready" if not gaps else "partial",
        "cache_hit": cache_hit,
        "available_sections": available_sections,
        "gaps": gaps,
    }
    if isinstance(payload.get("recent_windows"), dict):
        receipt_data["recent_windows"] = payload["recent_windows"]
    if isinstance(payload.get("session_breakdown"), dict):
        receipt_data["session_breakdown"] = payload["session_breakdown"]
    return receipt_data


async def _run_part(name: str, request: Awaitable[dict]) -> tuple[str, dict, str | None]:
    try:
        return name, await request, None
    except (OSError, httpx.HTTPError, RuntimeError, ValueError, TimeoutError) as exc:
        error = f"{name}：{exc}"
        return name, {"status": "unavailable", "error": error}, error


class SupplementalCollector:
    """每次采集独立保存截止时点、补充资料与缺口，各来源可独立降级。"""

    def __init__(self, evidence: dict) -> None:
        self.evidence = evidence
        binding = evidence["binding"]
        self.symbol = binding["symbol"]
        self.day = binding["trade_date"]
        self.slot = binding["slot"]
        self.cutoff = binding["cutoff"]
        self.previous = (evidence.get("data_gate") or {}).get("previous_session")
        self.secid = etf_secid(self.symbol)
        self.windows = _ready_ranges(evidence.get("recent_windows"), "windows")
        self.gaps: list[str] = []
        self.payload: dict = {
            "format": "volume-price-supplemental-v1",
            "symbol": self.symbol,
            "trade_date": self.day,
            "previous_session": self.previous,
            "slot": self.slot,
            "cutoff": self.cutoff,
            "timezone": "Asia/Shanghai",
            "context_version": binding["context_version"],
            "evidence_request_id": evidence["request_id"],
            "collected_at": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
        }

    def _requests(
        self,
        sources: SupplementalSources,
        include_disclosures: bool | None,
        metric_ticks: dict | None,
    ) -> dict[str, Awaitable[dict]]:
        closing = self.slot == "close"
        hhmm = self.cutoff[11:16]
        requests: dict[str, Awaitable[dict]] = {
            "order_flow_intraday": sources.fetch_order_flow_intraday(
                self.secid, self.day, cutoff_minute=hhmm
            )
        }
        if metric_ticks is not None:
            self.payload["tdx_ticks"] = metric_ticks
        else:
            cutoff_time = None if closing else f"{hhmm}:00"
            requests["tdx_ticks"] = sources.fetch_tdx_ticks(
                self.symbol,
                self.day,
                cutoff_time=cutoff_time,
                **({"recent_windows": self.windows} if self.windows else {}),
            )

        daily_max_date = self.day if closing else self.previous
        if daily_max_date is not None:
            requests["order_flow_daily"] = sources.fetch_order_flow_daily(
                self.secid, max_date=daily_max_date
            )
        else:
            gap = "order_flow_daily：缺少上一交易日上界，跳过日线资金流以防前视偏差"
            self.gaps.append(gap)
            self.payload["order_flow_daily"] = {"status": "unavailable", "error": gap, "klines": []}

        if self.evidence.get("evidence_mode") == "事后重建" and not closing:
            gap = (
                f"quote_snapshot：事后重建（目标截止 {self.cutoff}），跳过当前实时快照以防前视偏差"
            )
            self.gaps.append(gap)
            self.payload["quote_snapshot"] = {
                "status": "after_cutoff",
                "cutoff": self.cutoff,
                "reason": gap,
            }
        else:
            requests["quote_snapshot"] = sources.fetch_quote_snapshot(self.symbol)

        if include_disclosures is None:
            include_disclosures = closing
        if include_disclosures:
            days = [d for d in (self.previous, self.day) if d]
            requests["exchange_disclosures"] = sources.fetch_exchange_disclosures(self.symbol, days)
        return requests

    def _record(self, name: str, value: dict, error: str | None) -> None:
        if error is not None:
            self.gaps.append(error)
        elif name == "quote_snapshot" and isinstance(value, dict):
            value, gap = _apply_quote_snapshot_gate(
                value, trade_date=self.day, slot=self.slot, cutoff_iso=self.cutoff
            )
            if gap is not None:
                self.gaps.append(gap)
        elif name == "exchange_disclosures" and isinstance(value, dict):
            for sub_key in ("fund_shares", "margin"):
                info = (value.get(sub_key) or {}).get(self.day)
                if isinstance(info, dict) and info.get("status") != "ready":
                    self.gaps.append(f"{sub_key}({self.day})：{info.get('status')}")
        self.payload[name] = value

    def _attach_windows(self) -> None:
        flow = self.payload.get("order_flow_intraday")
        klines = flow.get("klines") if isinstance(flow, dict) else None
        minutes = self.evidence.get("continuous_minutes") or []
        ticks = self.payload.get("tdx_ticks")
        ticks = ticks if isinstance(ticks, dict) else {}
        by_window = ticks.get("by_recent_window")
        if self.windows:
            self.payload["recent_windows"] = _window_details(
                self.windows, by_window if isinstance(by_window, dict) else {}, klines, minutes
            )
        if self.slot != "close":
            return
        segments = _ready_ranges(self.evidence.get("session_breakdown"), "segments")
        if segments:
            sessions = ticks.get("by_session")
            sessions = sessions if isinstance(sessions, dict) else {}
            by_session = {
                "full_day": ticks.get("continuous")
                if isinstance(ticks.get("continuous"), dict)
                else None,
                "morning": sessions.get("morning"),
                "afternoon": sessions.get("afternoon"),
            }
            self.payload["session_breakdown"] = _window_details(
                segments, by_session, klines, minutes
            )

    async def collect(
        self,
        sources: SupplementalSources,
        *,
        include_disclosures: bool | None,
        metric_ticks: dict | None,
    ) -> dict:
        requests = self._requests(sources, include_disclosures, metric_ticks)
        results = await asyncio.gather(
            *(_run_part(name, request) for name, request in requests.items())
        )
        for name, value, error in results:
            self._record(name, value, error)
        self._attach_windows()
        self.payload["gaps"] = self.gaps
        return self.payload


def _window_details(
    ranges: dict[str, tuple[str, str]],
    ticks: dict,
    klines: list[str] | None,
    minutes: list[str],
) -> dict:
    deltas = (
        _order_flow_window_deltas(klines, ranges, minutes)
        if isinstance(klines, list) and klines
        else {}
    )
    return {
        key: {
            "start_minute": start,
            "end_minute": end,
            "order_flow": deltas.get(key),
            "tdx_ticks": ticks.get(key),
        }
        for key, (start, end) in ranges.items()
    }


async def collect_supplemental(
    settings: Settings,
    evidence: dict,
    evidence_path: Path,
    *,
    include_disclosures: bool | None = None,
    refresh: bool = False,
    metric_ticks: dict | None = None,
) -> dict:
    """采集标准补充交叉验证资料并写入同目录 supplemental-evidence.json。"""
    storage = FileStorage(settings.research.storage_path(), settings.research.storage)
    out_path = evidence_path.parent / "supplemental-evidence.json"
    if not refresh and out_path.is_file():
        existing = storage.read_json(out_path)
        if existing.get("evidence_request_id") == evidence["request_id"]:
            return _supplemental_receipt(existing, out_path, cache_hit=True)

    collector = SupplementalCollector(evidence)
    async with market_client(settings.research.data) as client:
        sources = SupplementalSources(settings.research.data, client, storage)
        payload = await collector.collect(
            sources,
            include_disclosures=include_disclosures,
            metric_ticks=metric_ticks,
        )
    storage.write_json(out_path, payload)
    return _supplemental_receipt(payload, out_path, cache_hit=False)
