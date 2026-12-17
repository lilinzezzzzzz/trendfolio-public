"""手动量价采集的公开行情适配器。只返回请求交易窗口内的资料。"""

import asyncio
import hashlib
import math
import re
import struct
from collections import Counter
from datetime import date, datetime, time
from typing import Any

import httpx
from pytdxdata.models import Adjust, KlinePeriod, TransactionRecord
from pytdxdata.pool.connection import TdxConnection
from pytdxdata.protocol.commands.transaction import MacTransactionCmd

from app.config import SHANGHAI
from app.infrastructure.files import FileStorage
from app.infrastructure.volume_price.minute_cache import MinuteCache
from app.providers.tdx_kline import PAGE_SIZE, VerifiedKlineCommand
from app.research_settings import DataSettings

HISTORY_PAGE_LIMIT = 32


def tdx_feed(host: str, port: int) -> str:
    return hashlib.sha256(f"{host}:{port}".encode()).hexdigest()[:16]


def market_client(settings: DataSettings) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=settings.sources.eastmoney.timeout_seconds,
        headers={"Referer": "https://quote.eastmoney.com/", "User-Agent": "Mozilla/5.0"},
    )


def etf_secid(symbol: str) -> str:
    if not re.fullmatch(r"[15][0-9]{5}", symbol):
        raise ValueError("仅支持沪深上市 ETF 的六位代码")
    return f"{int(symbol.startswith('5'))}.{symbol}"


class AuctionTicks(MacTransactionCmd):
    total: int

    def parse_response(self, body: bytes) -> list[TransactionRecord]:
        if len(body) < 39:
            raise ValueError("通达信分笔响应缺少头部")
        market, code, day = struct.unpack_from("<H22sI", body)
        count = int.from_bytes(body[29:31], "little")
        if (market, code.rstrip(b"\0"), day) != (self.market, self.code.encode(), self.ymd):
            raise ValueError("通达信分笔标的或日期不符")
        if count > self.count or len(body) < 39 + count * 18:
            raise ValueError("通达信分笔响应不完整")
        offset, total = struct.unpack_from("<II", body, 31)
        if offset != self.start or count > total:
            raise ValueError("通达信分笔页码不符")
        self.total = total
        return super().parse_response(body)


def bar(
    open_: float | None,
    close: float,
    high: float,
    low: float,
    volume: float,
    amount: float,
    *,
    allow_missing_open: bool = False,
) -> dict[str, float | None]:
    if allow_missing_open and open_ == 0.0:
        open_ = None
    prices = (close, high, low) if open_ is None else (open_, close, high, low)
    if not all(math.isfinite(n) for n in (*prices, volume, amount)):
        raise ValueError("分钟行情含非有限值")
    if open_ is None:
        if not (0 < low <= close <= high):
            raise ValueError("分钟 OHLC 无效")
    elif not (0 < low <= min(open_, close) <= max(open_, close) <= high):
        raise ValueError("分钟 OHLC 无效")
    if volume < 0 or amount < 0:
        raise ValueError("分钟成交量额为负")
    return dict(open=open_, close=close, high=high, low=low, volume=volume, amount=amount)


class MinuteSources:
    def __init__(
        self,
        settings: DataSettings,
        client: httpx.AsyncClient,
        storage: FileStorage,
        *,
        refresh: bool = False,
        bounded: bool = False,
    ):
        self.settings = settings
        self.client = client
        self.storage = storage
        self.refresh = refresh
        self.bounded = bounded
        self.requests: Counter[str] = Counter()

    async def eastmoney(self, secid: str, days: list[str], times: list[str], *, trends: bool):
        """trends 单列开盘竞价，kline 提供对照价格或同窗读数核对。"""
        route = "trends2" if trends else "kline"
        params = {
            "secid": secid,
            "fields1": "f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58",
            "ut": "7eea3edcaed734bea9cbfc24409ed989",
        }
        if trends:
            params.update(ndays="5", iscr="0")
        else:
            params.update(
                klt="1",
                fqt="0",
                beg=days[0].replace("-", ""),
                end=days[-1].replace("-", ""),
                lmt="1600",
            )
        host = "push2his" if trends else "push2"
        url = f"https://{host}.eastmoney.com/api/qt/stock/{route}/get"
        self.requests["eastmoney_http"] += 1
        response = await self.client.get(url, params=params)
        response.raise_for_status()
        payload = response.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        if (
            not isinstance(data, dict)
            or data.get("code") != secid.split(".")[1]
            or str(data.get("market")) != secid.split(".")[0]
        ):
            raise ValueError("东方财富未返回所请求市场与代码")
        sessions = {day: {} for day in days}
        auctions = {}
        lines = data.get("trends" if trends else "klines")
        if not isinstance(lines, list):
            raise ValueError("东方财富响应缺少分钟序列")
        for line in lines:
            if not isinstance(line, str):
                raise ValueError("东方财富分钟字段无效")
            stamp, opening, close, high, low, volume, amount, *_ = line.split(",")
            day, minute = stamp.split()
            if day not in sessions or (minute not in times and minute != "09:30"):
                continue
            if minute == "09:30":
                if day in auctions:
                    raise ValueError(f"{day} 开盘竞价记录重复")
                o_val, c_val, h_val, l_val = map(float, (opening, close, high, low))
                if trends and o_val == 0.0 and 0 < l_val == c_val == h_val:
                    o_val = c_val
                auction = bar(o_val, c_val, h_val, l_val, float(volume) * 100, float(amount))
                auctions[day] = {k: auction[k] for k in ("close", "volume", "amount")}
                continue
            if minute in sessions[day]:
                raise ValueError(f"{day} {minute} 分钟重复")
            sessions[day][minute] = bar(
                *map(float, (opening, close, high, low)),
                float(volume) * 100,
                float(amount),
                allow_missing_open=trends,
            )
        missing_open_days = sorted(
            day
            for day, rows in sessions.items()
            if any(row.get("open") is None for row in rows.values())
        )
        return {
            "source": url,
            "secid": secid,
            "fetched_at": datetime.now(SHANGHAI).isoformat(),
            "sessions": sessions,
            "auctions": auctions,
            "missing_open_days": missing_open_days,
        }

    async def _auction(self, conn, market: int, symbol: str, day: str, first: dict):
        # 报文给出当日总记录数。从最早一页读取，避免下载整天分笔。
        first_lots = 0
        auction = []
        ymd = int(day.replace("-", ""))
        self.requests["tdx_tick_page"] += 1
        head = AuctionTicks(market, symbol, ymd, 0, 1)
        await conn.execute(head)
        pos = max(0, head.total - 1000)
        page = AuctionTicks(market, symbol, ymd, pos, 1000)
        self.requests["tdx_tick_page"] += 1
        rows = await conn.execute(page)
        if not rows or (rows[0].time >= "09:25:00" and pos + len(rows) < page.total):
            raise ValueError(f"{day} 分笔缺开盘覆盖")
        if rows[-1].time < "09:31:00" and pos > 0:
            raise ValueError(f"{day} 分笔首页未覆盖首分钟")
        for row in rows:
            if "09:30:00" <= row.time < "09:31:00":
                first_lots += int(row.vol)
            elif "09:25:00" <= row.time < "09:30:00" and row.bs_flag != 8:
                auction.append((row.time, int(row.vol), round(row.price, 6)))
        shares = sum(v * 100 for _, v, _ in auction)
        amount = sum(v * 100 * price for _, v, price in auction)
        # MAC 分钟量为 float32 份，分笔增量为手。允许一手舍入误差。
        if not math.isclose(first["volume"], shares + first_lots * 100, rel_tol=1e-7, abs_tol=100):
            raise ValueError(f"{day} 首分钟与竞价/连续成交无法勾稽")
        if first["volume"] < shares or first["amount"] < amount:
            raise ValueError(f"{day} 首分钟量额小于集合竞价")
        return {
            "volume": shares,
            "amount": amount,
            "matches": auction,
            "first_continuous_lots": first_lots,
        }

    async def tdx(
        self,
        symbol: str,
        days: list[str],
        times: list[str],
        *,
        history_feed: str | None = None,
    ) -> dict[str, Any]:
        """历史补采限定主证据节点，保留逐日命中的缓存，避免因断连丢失其他样本。"""
        market = int(symbol.startswith("5"))
        failures = []
        for server in self.settings.sources.tdx.servers:
            feed = tdx_feed(server.host, server.port)
            if history_feed is not None and feed != history_feed:
                continue
            cache = MinuteCache(self.storage, feed, symbol)
            cached = {}
            rejected = {}
            if not self.refresh:
                for day in days:
                    try:
                        record = cache.load(day, times)
                    except (OSError, KeyError, TypeError, ValueError) as exc:
                        if history_feed is None:
                            raise
                        rejected[day] = f"分钟缓存不可用：{type(exc).__name__}"
                        continue
                    if record is not None:
                        cached[day] = record
            missing = [day for day in days if day not in cached and day not in rejected]
            conn = TdxConnection(
                server.host, server.port, self.settings.sources.tdx.timeout_seconds
            )
            try:
                result = {
                    "source": "tdx:pytdxdata:mac_minute",
                    "secid": f"{market}.{symbol}",
                    "sessions": {},
                    "auctions": {},
                    "source_gaps": rejected,
                    "lunch_label_checks": {},
                    "fetched_at_by_day": {},
                    "feed": feed,
                }
                if missing:
                    self.requests["tdx_connect"] += 1
                    try:
                        if history_feed is None:
                            await conn.connect()
                        async with asyncio.timeout(self.settings.daily.timeout_seconds):
                            if history_feed is not None:
                                await conn.connect()
                            window = await self._tdx_window(
                                conn,
                                market,
                                symbol,
                                missing,
                                times,
                                history=history_feed is not None,
                            )
                        result.update(window)
                        result["source_gaps"].update(rejected)
                    except (OSError, RuntimeError, ValueError, struct.error) as exc:
                        if history_feed is None:
                            raise
                        for day in missing:
                            result["source_gaps"][day] = f"历史分钟补采失败：{type(exc).__name__}"
                        missing = []
                    for day in missing:
                        result["fetched_at_by_day"][day] = result["fetched_at"]
                        minutes = result["sessions"][day]
                        if day not in result["auctions"] or not all(t in minutes for t in times):
                            continue
                        cache.save(
                            day,
                            times[-1],
                            minutes,
                            result["auctions"][day],
                            result["fetched_at"],
                            result["lunch_label_checks"].get(day),
                        )
                for day, record in cached.items():
                    result["sessions"][day] = {t: record["minutes"][t] for t in times}
                    result["auctions"][day] = record["auction"]
                    result["fetched_at_by_day"][day] = record["fetched_at"]
                    if "11:30" in times and record["lunch_check"]:
                        result["lunch_label_checks"][day] = record["lunch_check"]
                return result
            except (OSError, ValueError, RuntimeError) as exc:
                failures.append(f"{type(exc).__name__}: {exc}")
            finally:
                await conn.close()
        raise ValueError("通达信分时取数失败：" + "，".join(failures))

    async def _tdx_window(
        self,
        conn: TdxConnection,
        market: int,
        symbol: str,
        days: list[str],
        times: list[str],
        *,
        history: bool = False,
    ) -> dict[str, Any]:
        sessions = {day: {} for day in days}
        lunch_candidates = {}
        errors = {}
        first_day = date.fromisoformat(days[0])
        pos = 0
        oldest = None
        while True:
            if (history or self.bounded) and pos >= HISTORY_PAGE_LIMIT * PAGE_SIZE:
                for day, minutes in sessions.items():
                    if "09:31" not in minutes:
                        errors[day] = "已到历史分钟分页上限"
                break
            self.requests["tdx_minute_page"] += 1
            try:
                rows = await conn.execute(
                    VerifiedKlineCommand(
                        market,
                        symbol,
                        KlinePeriod.MIN_1,
                        Adjust.NONE,
                        pos,
                        PAGE_SIZE,
                    ),
                )
            except (OSError, ValueError, struct.error) as exc:
                if not history:
                    raise
                for day, minutes in sessions.items():
                    if not minutes:
                        errors[day] = f"历史分钟分页失败：{type(exc).__name__}"
                break
            if not rows:
                break
            first = (rows[0].trading_date, rows[0].hour, rows[0].minute)
            if oldest is not None and first >= oldest:
                raise ValueError("通达信分钟线分页未向前推进")
            oldest = first
            for row in rows:
                day = row.trading_date
                minute = time(row.hour, row.minute).strftime("%H:%M")
                if day not in sessions:
                    continue
                if minute == "13:00" and "11:30" in times:
                    lunch_candidates[day] = row
                if minute not in times:
                    continue
                if minute in sessions[day]:
                    raise ValueError(f"{day} {minute} 分钟重复")
                sessions[day][minute] = bar(
                    *[round(price, 6) for price in (row.open, row.close, row.high, row.low)],
                    row.vol,
                    row.amount,
                )
            if (first <= (first_day.isoformat(), 9, 31)) or len(rows) < PAGE_SIZE:
                break
            pos += len(rows)

        auctions, lunch_checks = {}, {}
        for day in reversed(days) if history else days:
            minutes = sessions[day]
            if "09:31" not in minutes:
                continue
            # 部分 MAC 批次把上午末窗标在 13:00。仅当同日东财 11:30
            # 的 OHLC 和量额逐项一致时使用，保留两端原值供复核。
            if "11:30" not in minutes and day in lunch_candidates:
                candidate = lunch_candidates[day]
                try:
                    proof = await self.eastmoney(
                        f"{market}.{symbol}", [day], ["11:30"], trends=False
                    )
                    matched = proof["sessions"][day].get("11:30")
                    tdx_bar = bar(
                        *[
                            round(n, 6)
                            for n in (
                                candidate.open,
                                candidate.close,
                                candidate.high,
                                candidate.low,
                            )
                        ],
                        candidate.vol,
                        candidate.amount,
                    )
                    if matched and all(
                        math.isclose(value, matched[key], rel_tol=1e-7, abs_tol=1e-8)
                        for key, value in tdx_bar.items()
                    ):
                        minutes["11:30"] = tdx_bar
                        lunch_checks[day] = {"tdx_original_label": "13:00", "confirmation": proof}
                except (OSError, httpx.HTTPError, ValueError) as exc:
                    errors[day] = str(exc)
            try:
                auctions[day] = await self._auction(conn, market, symbol, day, minutes["09:31"])
            except ValueError as exc:
                errors[day] = str(exc)
            except OSError as exc:
                if not history:
                    raise
                errors[day] = f"开盘分笔补采失败：{type(exc).__name__}"
        return {
            "source": "tdx:pytdxdata:mac_minute",
            "secid": f"{market}.{symbol}",
            "fetched_at": datetime.now(SHANGHAI).isoformat(),
            "sessions": sessions,
            "auctions": auctions,
            "source_gaps": errors,
            "lunch_label_checks": lunch_checks,
        }
