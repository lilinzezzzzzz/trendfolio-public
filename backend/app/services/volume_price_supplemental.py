"""以主证据为边界采集分笔、分档资金、快照与日终披露。"""

import asyncio
from collections.abc import Awaitable
from datetime import datetime
from pathlib import Path

import httpx

from app.config import SHANGHAI, Settings
from app.domain.quote_check import check_quotes, live_window
from app.domain.trade_flow import apply_quote_snapshot_gate, order_flow_window_deltas, ready_ranges
from app.infrastructure.files import FileStorage
from app.infrastructure.volume_price.archive import SupplementalArchive
from app.providers.volume_price import etf_secid, market_client
from app.providers.volume_price_supplemental import (
    SHARES_PER_LOT,
    SupplementalSources,
    parse_order_flow,
)
from app.utils.hashing import file_sha256

SUPPLEMENTAL_SECTIONS = (
    "tdx_ticks",
    "order_flow_intraday",
    "order_flow_daily",
    "quote_snapshot",
    "hithink_check",
    "exchange_disclosures",
)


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
        "supplemental_sha256": file_sha256(out_path),
        "status": "ready" if not gaps else "partial",
        "cache_hit": cache_hit,
        "available_sections": available_sections,
        "gaps": gaps,
    }
    if "hithink_check" in payload:
        receipt_data["hithink_check"] = payload["hithink_check"]
    if isinstance(payload.get("recent_windows"), dict):
        receipt_data["recent_windows"] = payload["recent_windows"]
    if isinstance(payload.get("session_breakdown"), dict):
        receipt_data["session_breakdown"] = payload["session_breakdown"]
    return receipt_data


async def _run_part(name: str, request: Awaitable[dict]) -> tuple[str, dict, str | None]:
    try:
        return name, await request, None
    except (OSError, httpx.HTTPError, RuntimeError, ValueError, TimeoutError) as exc:
        if name == "hithink_check":
            error = (
                "同花顺快照请求超时"
                if isinstance(exc, TimeoutError)
                else "同花顺快照请求或校验失败"
            )
            return name, {"status": "unavailable", "warnings": [error]}, error
        error = f"{name}：{exc}"
        return name, {"status": "unavailable", "error": error}, error


class SupplementalCollector:
    """每次采集独立保存截止时点、补充资料与缺口，各来源可独立降级。"""

    def __init__(self, evidence: dict, *, live: bool = True) -> None:
        self.live = live
        self.evidence = evidence
        binding = evidence["binding"]
        self.symbol = binding["symbol"]
        self.day = binding["trade_date"]
        self.slot = binding["slot"]
        self.cutoff = binding["cutoff"]
        self.previous = (evidence.get("data_gate") or {}).get("previous_session")
        self.secid = etf_secid(self.symbol)
        self.windows = ready_ranges(evidence.get("recent_windows"), "windows")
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
            if (
                self.live
                and self.slot == "intraday"
                and self.evidence.get("evidence_mode") == "当时采集"
                and sources.settings.sources.hithink.enabled
            ):
                if live_window(datetime.fromisoformat(self.cutoff), datetime.now(SHANGHAI)):
                    requests["hithink_check"] = sources.fetch_hithink_snapshot(self.symbol)
                else:
                    reason = "已超出盘中同轮快照核验窗口"
                    self.gaps.append(reason)
                    self.payload["hithink_check"] = {"status": "unavailable", "warnings": [reason]}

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
            value, gap = apply_quote_snapshot_gate(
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
        segments = ready_ranges(self.evidence.get("session_breakdown"), "segments")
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
        snapshot = self.payload.get("hithink_check")
        if snapshot and "quote" in snapshot:
            check = check_quotes(
                snapshot,
                self.payload["quote_snapshot"],
                cutoff=datetime.fromisoformat(self.cutoff),
                symbol=self.symbol,
                shares_per_lot=SHARES_PER_LOT,
            )
            self.payload["hithink_check"] = check
            self.gaps.extend(f"hithink_check：{warning}" for warning in check["warnings"])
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
        order_flow_window_deltas(parse_order_flow(klines), ranges, minutes)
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
    evidence_sha256: str,
    include_disclosures: bool | None = None,
    refresh: bool = False,
    metric_ticks: dict | None = None,
    live: bool = True,
) -> dict:
    """采集标准补充交叉验证资料并写入同目录 supplemental-evidence.json。"""
    storage = FileStorage(settings.research.storage_path(), settings.research.storage)
    archive = SupplementalArchive(storage, evidence_path)
    request_id = evidence["request_id"]

    def verified_cache() -> dict | None:
        archive.verify_main(request_id, evidence_sha256)
        return None if refresh else archive.lookup(request_id)

    async with archive.lock():
        cached = verified_cache()
        if cached is not None:
            return _supplemental_receipt(cached, archive.path, cache_hit=True)

    collector = SupplementalCollector(evidence, live=live)
    async with market_client(settings.research.data) as client:
        sources = SupplementalSources(settings.research.data, client, storage)
        payload = await collector.collect(
            sources,
            include_disclosures=include_disclosures,
            metric_ticks=metric_ticks,
        )
    # 网络采集期间主证据可能被刷新，或另一个调用已完成同一请求。
    async with archive.lock():
        cached = verified_cache()
        if cached is not None:
            return _supplemental_receipt(cached, archive.path, cache_hit=True)
        archive.save(payload)
        return _supplemental_receipt(payload, archive.path, cache_hit=False)
