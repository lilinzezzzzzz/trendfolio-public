"""沪深交易所 ETF 份额。只查询基金规模，不连带查询两融。"""

import asyncio
import json
import re
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

import httpx

from app.config import SHANGHAI
from app.infrastructure.files import FileStorage
from app.infrastructure.minute_cache import content_hash
from app.schemas.turnover import ShareHistory, ShareObservation

SSE_URL = "https://query.sse.com.cn/commonQuery.do"
SZSE_URL = "https://www.szse.cn/api/report/ShowReport/data"


def parse_shares(
    payload: object,
    symbol: str,
    dates: list[str],
    fetched_at: datetime,
) -> dict[str, ShareObservation | None]:
    """沪市 TOT_VOL 为万份，深市依表头识别单位。缺行不入表，异常行单日记空。"""
    unit: Literal["份", "万份"]
    source: Literal["SSE", "SZSE"]
    if symbol.startswith("5"):
        if not isinstance(payload, dict) or payload.get("actionErrors"):
            raise ValueError("沪市份额响应无效")
        rows = payload["result"]
        code, day, field = "SEC_CODE", "STAT_DATE", "TOT_VOL"
        unit = "万份"
        source = "SSE"
    else:
        if not isinstance(payload, list) or len(payload) != 1:
            raise ValueError("深市份额响应无效")
        table = payload[0]
        meta = table["metadata"]
        if table.get("error") or meta["catalogid"] != "scsj_fund_jjgm":
            raise ValueError("深市份额表无效")
        rows = table["data"]
        code, day, field = "fund_code", "size_date", "current_size"
        title = meta["cols"][field].replace("<br>", "").strip()
        if title not in {"基金规模(万份)", "基金规模(份)"}:
            raise ValueError("深市份额单位不明")
        unit = "万份" if title == "基金规模(万份)" else "份"
        source = "SZSE"
    if not isinstance(rows, list):
        raise ValueError("缺少份额明细")
    result: dict[str, ShareObservation | None] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("份额行无效")
        key = row.get(day)
        if row.get(code) != symbol or not isinstance(key, str) or key not in dates:
            continue
        raw = str(row.get(field)).strip()
        pattern = r"(?:[0-9]{1,16}|[0-9]{1,3}(?:,[0-9]{3}){1,5})(?:\.[0-9]{1,8})?"
        if key in result or not re.fullmatch(pattern, raw):
            result[key] = None
            continue
        value = Decimal(raw.replace(",", "")) * (10000 if unit == "万份" else 1)
        if value != value.to_integral_value():
            result[key] = None
            continue
        try:
            result[key] = ShareObservation(
                symbol=symbol,
                stat_date=key,
                source=source,
                raw_value=raw,
                raw_unit=unit,
                shares=int(value),
                name=row.get("SEC_NAME" if source == "SSE" else "security_short_name"),
                etf_type=row.get("ETF_TYPE"),
                sequence=row.get("NUM"),
                fetched_at=fetched_at,
            )
        except ValueError:
            result[key] = None
    return result


async def fetch_shares(
    client: httpx.AsyncClient,
    symbol: str,
    dates: list[str],
) -> dict[str, ShareObservation | None]:
    if symbol.startswith("5"):
        url = SSE_URL
        referer = "https://www.sse.com.cn/"
        params = {
            "isPagination": "true",
            "pageHelp.pageSize": "10000",
            "pageHelp.pageNo": "1",
            "pageHelp.beginPage": "1",
            "pageHelp.cacheSize": "1",
            "pageHelp.endPage": "1",
            "sqlId": "COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L",
            "STAT_DATE": dates[0],
        }
    else:
        url = SZSE_URL
        referer = "https://www.szse.cn/market/fund/volume/etf/index.html"
        params = {
            "SHOWTYPE": "JSON",
            "CATALOGID": "scsj_fund_jjgm",
            "TABKEY": "tab1",
            "txtDm": symbol,
            "jjlb": "ETF",
            "txtStart": dates[0],
            "txtEnd": dates[-1],
        }
    headers = {"Referer": referer}
    async with client.stream("GET", url, params=params, headers=headers) as response:
        response.raise_for_status()
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > 4_000_000:
                raise ValueError("份额响应过大")
    return parse_shares(json.loads(body), symbol, dates, datetime.now(SHANGHAI))


def _cached_versions(
    storage: FileStorage,
    path: Path,
    symbol: str,
    day: str,
) -> list[ShareObservation]:
    envelope = storage.read_json(path)
    rows = envelope["versions"]
    if not rows or content_hash({"versions": rows}) != envelope["sha256"]:
        raise ValueError("份额缓存内容不符")
    versions = [ShareObservation.model_validate(row) for row in rows]
    now = datetime.now(SHANGHAI)
    for item in versions:
        if item.symbol != symbol or item.stat_date != day or item.fetched_at > now:
            raise ValueError("份额缓存身份或取得时间不符")
    return versions


async def share_history(
    storage: FileStorage,
    client: httpx.AsyncClient,
    symbol: str,
    dates: list[str],
    requests: Counter[str],
    refresh: bool,
) -> ShareHistory:
    """逐日保留首次取得时间，份额修订时追加版本，不改写此前证据。"""
    if not re.fullmatch(r"[15][0-9]{5}", symbol) or dates != sorted(set(dates)):
        raise ValueError("份额标的或日期顺序无效")
    if any(date.fromisoformat(d).isoformat() != d for d in dates):
        raise ValueError("份额统计日期无效")
    root = storage.directory / "volume-price-cache" / "fund-shares-v1" / symbol
    if not root.resolve().is_relative_to(storage.directory):
        raise ValueError("份额路径无效")
    records: dict[str, list[ShareObservation]] = {}
    gaps: dict[str, str] = {}
    limit = asyncio.Semaphore(3)
    pending: set[str] = set()
    preliminary: set[str] = set()
    not_disclosed: list[str] = []

    async def collect(batch: list[str]) -> None:
        async with limit:
            requests["fund_shares_http"] += 1
            try:
                result = await fetch_shares(client, symbol, batch)
            except (
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                OSError,
                httpx.HTTPError,
            ) as exc:
                for day in batch:
                    gaps[day] = f"交易所份额不可用：{type(exc).__name__}"
                pending.difference_update(batch)
                return
            for day in batch:
                pending.discard(day)
                if day not in result:
                    not_disclosed.append(day)
                    gaps[day] = "未取得匹配标的与统计日的份额"
                    continue
                item = result[day]
                if item is None:
                    gaps[day] = "份额重复、数值或字段无效"
                    continue
                versions = records.setdefault(day, [])
                if not versions or versions[-1].shares != item.shares or day in preliminary:
                    versions.append(item)
                    rows = [v.model_dump(mode="json") for v in versions]
                    envelope = {"versions": rows, "sha256": content_hash({"versions": rows})}
                    storage.write_json(root / f"{day}.json", envelope)
                gaps.pop(day, None)

    async with storage.lock(root / "history.lock"):
        today = datetime.now(SHANGHAI).date().isoformat()
        for day in dates:
            path = root / f"{day}.json"
            if path.is_file():
                try:
                    records[day] = _cached_versions(storage, path, symbol, day)
                except ValueError, KeyError, TypeError, OSError:
                    gaps[day] = "份额缓存校验失败"
            if day in records and day < today:
                # 当晚的参考份额可能次晨修订。次日重新取证，仍保留旧版本。
                fetched = records[day][-1].fetched_at.astimezone(SHANGHAI)
                if fetched.date().isoformat() == day:
                    preliminary.add(day)
            if refresh or day not in records or day in preliminary:
                pending.add(day)
        # 深市按标的查询，每页最多 20 条。沪市每个统计日返回全市场。
        size = 1 if symbol.startswith("5") else 20
        try:
            async with asyncio.timeout(25), asyncio.TaskGroup() as tasks:
                for end in range(len(dates), 0, -size):
                    batch = [d for d in dates[max(0, end - size) : end] if d in pending]
                    if batch:
                        tasks.create_task(collect(batch))
        except TimeoutError:
            for day in pending:
                gaps[day] = "份额采集超时"
    return ShareHistory(
        observations={d: records[d] for d in dates if d in records},
        gaps=gaps,
        not_disclosed=sorted(not_disclosed),
    )
