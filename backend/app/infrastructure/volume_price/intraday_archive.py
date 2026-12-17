"""按标的和交易日读取真实报价与已冻结的盘中报告。"""

import hashlib
import json
import re
from contextlib import AbstractAsyncContextManager
from datetime import date, datetime
from itertools import islice
from pathlib import Path
from uuid import UUID, uuid4

from app.config import SHANGHAI
from app.infrastructure.files import FileStorage
from app.schemas.intraday import IntradayArchive, IntradayReport, QuotePoint
from app.utils.hashing import json_sha256


def archive_day(storage: FileStorage, symbol: str, day: str) -> Path:
    if not re.fullmatch("[15][0-9]{5}", symbol) or date.fromisoformat(day).isoformat() != day:
        raise ValueError("标的或交易日无效")
    root = storage.directory.parent / "volume-price" / symbol / day
    if not root.resolve().is_relative_to(storage.directory.parent):
        raise ValueError("归档目录无效")
    return root


def quote_point(snapshot: dict, symbol: str, day: str) -> QuotePoint:
    parsed = snapshot["parsed"]
    prefix = "sh" if symbol.startswith("5") else "sz"
    if (
        snapshot["status"] != "ready"
        or parsed["symbol"] != symbol
        or snapshot["source"] != f"https://qt.gtimg.cn/q={prefix}{symbol}"
        or not re.fullmatch("[0-9]{14}", parsed["quote_time"])
    ):
        raise ValueError("快照标的不匹配")
    stamp = datetime.strptime(parsed["quote_time"], "%Y%m%d%H%M%S").replace(tzinfo=SHANGHAI)
    fetched = datetime.fromisoformat(snapshot["fetched_at"])
    if stamp.date().isoformat() != day or fetched.tzinfo is None or stamp > fetched:
        raise ValueError("报价日期或时点无效")
    return QuotePoint.model_validate(
        {
            **parsed,
            "quote_time": stamp,
            "fetched_at": fetched,
            "source": "腾讯行情",
        }
    )


def save_quote(storage: FileStorage, snapshot: dict, symbol: str, day: str) -> None:
    point = quote_point(snapshot, symbol, day)
    root = archive_day(storage, symbol, day)
    path = root / "quotes" / f"{point.quote_time:%H%M%S}-{uuid4()}.json"
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("快照路径无效")
    storage.write_json(path, snapshot)


def read_archive(storage: FileStorage, symbol: str, day: date) -> IntradayArchive:
    key = day.isoformat()
    root = archive_day(storage, symbol, key)
    quotes: dict[datetime, QuotePoint] = {}
    reports: dict[str, IntradayReport] = {}
    gaps = []
    for pattern, limit in (
        ("*/supplemental-evidence.json", 256),
        ("quotes/*.json", 256),
        ("metrics/*/report.json", 64),
    ):
        for index, path in enumerate(islice(root.glob(pattern), limit + 1)):
            if index == limit:
                gaps.append(f"单日归档达到读取上限 {limit}，仅列出部分记录")
                break
            try:
                if (
                    not path.resolve().is_relative_to(root.resolve())
                    or path.stat().st_size > 4000000
                ):
                    raise ValueError("归档路径或大小无效")
                payload = storage.read_json(path)
                if path.name == "report.json":
                    if json_sha256(payload["report"]) != payload["sha256"]:
                        raise ValueError("报告校验失败")
                    report = IntradayReport.model_validate(payload["report"])
                    if report.symbol != symbol or report.trade_date != day:
                        raise ValueError("报告身份不符")
                    prior = reports.get(report.cutoff)
                    if not prior or report.generated_at > prior.generated_at:
                        reports[report.cutoff] = report
                    continue
                if path.name == "supplemental-evidence.json":
                    if payload.get("symbol") != symbol or payload.get("trade_date") != key:
                        continue
                    payload = payload.get("quote_snapshot", {})
                if payload.get("status") == "ready":
                    point = quote_point(payload, symbol, key)
                    quotes[point.quote_time] = point
            except OSError, ValueError, KeyError, TypeError, AttributeError:
                gaps.append("存在无法核验的历史附件")
    if len(reports) > 16:
        gaps.append("仅列出最近 16 个截止分钟，其他时点可手动指定")
    return IntradayArchive(
        symbol=symbol,
        trade_date=day,
        reports=[reports[t] for t in sorted(reports, reverse=True)[:16]],
        quotes=[quotes[t] for t in sorted(quotes)],
        gaps=list(dict.fromkeys(gaps)),
    )


def supplemental_inputs(receipt: dict, extended: bool, slot: str) -> tuple[dict, Path, dict | None]:
    evidence_path = Path(receipt["evidence_file"])
    evidence = load_main_evidence(receipt, receipt["context_version"])
    ticks = None
    if extended:
        attachment = receipt["metrics"]
        raw = Path(attachment["evidence_file"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != attachment["evidence_sha256"]:
            raise ValueError("指标附件指纹不符")
        ticks = json.loads(raw)["tick_evidence"]["current"] or None
        if ticks and slot == "close":
            ticks = ticks.get("full_session")
    return evidence, evidence_path, ticks


def load_main_evidence(receipt: dict, context_version: str) -> dict:
    path = Path(receipt["evidence_file"])
    raw = path.read_bytes()
    evidence = json.loads(raw)
    binding = evidence["binding"]
    if (
        hashlib.sha256(raw).hexdigest() != receipt["evidence_sha256"]
        or context_version != binding["context_version"]
        or receipt["request_id"] != evidence["request_id"]
    ):
        raise ValueError("主证据或上下文校验失败")
    return evidence


class MetricsArchive:
    """只有可复用附件进入索引，公开回放文件与原始证据分别保存。"""

    def __init__(self, storage: FileStorage, identity: dict) -> None:
        self.storage = storage
        self.identity = identity
        binding = identity["binding"]
        self.root = archive_day(storage, binding["symbol"], binding["trade_date"]) / "metrics"
        if not self.root.resolve().is_relative_to(self.root.parent.resolve()):
            raise ValueError("指标附件路径无效")
        cache = storage.directory / "volume-price-cache"
        self.index = cache / f"{json_sha256(identity)}.json"

    def lock(self) -> AbstractAsyncContextManager[None]:
        return self.storage.lock(self.index.with_suffix(".lock"))

    def lookup(self) -> tuple[dict, Path] | None:
        if not self.index.is_file():
            return None
        pointer = self.storage.read_json(self.index)
        out = self.root / str(UUID(pointer["id"])) / "evidence.json"
        payload = self.storage.read_json(out)
        if json_sha256(payload) != pointer["sha256"] or payload["identity"] != self.identity:
            raise ValueError("盘中附件校验失败")
        return payload["report"], out

    def save(self, payload: dict, *, cacheable: bool) -> Path:
        identifier = str(uuid4())
        out = self.root / identifier / "evidence.json"
        out.parent.mkdir(parents=True)
        self.storage.write_json(out, payload)
        if self.identity["extended"]:
            public = IntradayReport.model_validate(payload["report"]).model_dump(mode="json")
            self.storage.write_json(
                out.with_name("report.json"),
                {"report": public, "sha256": json_sha256(public)},
            )
        if cacheable:
            self.storage.write_json(
                self.index,
                {"id": identifier, "sha256": json_sha256(payload)},
            )
        return out
