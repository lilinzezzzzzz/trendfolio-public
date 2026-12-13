"""按标的和交易日读取真实报价与已冻结的盘中报告。"""

import re
from datetime import date, datetime
from itertools import islice
from pathlib import Path
from uuid import uuid4

import httpx

from app.config import SHANGHAI
from app.infrastructure.files import FileStorage
from app.infrastructure.minute_cache import content_hash
from app.providers.volume_price_supplemental import SupplementalSources
from app.schemas.intraday import IntradayArchive, IntradayReport, QuotePoint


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


async def capture_quote(
    storage: FileStorage,
    sources: SupplementalSources,
    symbol: str,
    day: str,
) -> str | None:
    try:
        snapshot = await sources.fetch_quote_snapshot(symbol)
        point = quote_point(snapshot, symbol, day)
        root = archive_day(storage, symbol, day)
        path = root / "quotes" / f"{point.quote_time:%H%M%S}-{uuid4()}.json"
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("快照路径无效")
        storage.write_json(path, snapshot)
    except (httpx.HTTPError, OSError, KeyError, ValueError, TypeError) as exc:
        return f"本次报价快照不可用：{type(exc).__name__}"
    return None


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
                    if content_hash(payload["report"]) != payload["sha256"]:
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
