"""量价策略标准补充交叉验证资料采集与清洗。"""

import asyncio
import hashlib
import math
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from typing import Any

import anyio
import httpx
from pytdxdata.pool.connection import TdxConnection

from app.config import SHANGHAI
from app.infrastructure.files import FileStorage
from app.providers.fund_shares import share_history
from app.providers.volume_price import AuctionTicks
from app.research_settings import DataSettings

SHARES_PER_LOT = 100
TICK_PAGE_LIMIT = 8


def _empty_side() -> dict[str, Any]:
    return {"records": 0, "lots": 0, "shares": 0, "amount_cny": 0.0}


def _add_side(bucket: dict[str, Any], lots: int, amount: float) -> None:
    bucket["records"] += 1
    bucket["lots"] += lots
    bucket["shares"] += lots * SHARES_PER_LOT
    bucket["amount_cny"] = round(bucket["amount_cny"] + amount, 2)


def _summarize_price_distribution(
    price_shares: dict[float, int],
    *,
    value_area_target: float = 0.70,
) -> dict[str, Any] | None:
    """按成交份数汇总分价筹码分布，计算成交峰值价（POC）与 70% 成交密集区。"""
    levels = sorted((price, shares) for price, shares in price_shares.items() if shares > 0)
    if not levels:
        return None
    total_shares = sum(shares for _, shares in levels)
    if total_shares <= 0:
        return None
    poc_idx = max(range(len(levels)), key=lambda idx: (levels[idx][1], levels[idx][0]))
    poc_price, poc_shares = levels[poc_idx]
    low_idx = poc_idx
    high_idx = poc_idx
    covered = poc_shares
    target_shares = total_shares * value_area_target
    while covered < target_shares and (low_idx > 0 or high_idx < len(levels) - 1):
        down_shares = levels[low_idx - 1][1] if low_idx > 0 else -1
        up_shares = levels[high_idx + 1][1] if high_idx < len(levels) - 1 else -1
        if up_shares > down_shares:
            high_idx += 1
            covered += up_shares
        elif down_shares > up_shares:
            low_idx -= 1
            covered += down_shares
        else:
            if low_idx > 0:
                low_idx -= 1
                covered += down_shares
            if high_idx < len(levels) - 1:
                high_idx += 1
                covered += up_shares
    return {
        "poc_price": poc_price,
        "poc_shares": poc_shares,
        "poc_ratio_pct": round(100.0 * poc_shares / total_shares, 2),
        "value_area_low": levels[low_idx][0],
        "value_area_high": levels[high_idx][0],
        "value_area_coverage_pct": round(100.0 * covered / total_shares, 2),
        "price_levels": len(levels),
    }


def _finalize_continuous(
    buy: dict[str, Any],
    sell: dict[str, Any],
    neutral: dict[str, Any],
    price_shares: dict[float, int] | None = None,
) -> dict[str, Any]:
    total_shares = buy["shares"] + sell["shares"] + neutral["shares"]
    total_amount = round(buy["amount_cny"] + sell["amount_cny"] + neutral["amount_cny"], 2)
    classified_amount = round(buy["amount_cny"] + sell["amount_cny"], 2)
    net_amount = round(buy["amount_cny"] - sell["amount_cny"], 2)
    net_ratio = round(100.0 * net_amount / total_amount, 4) if total_amount > 0 else None
    buy_ratio = (
        round(100.0 * buy["amount_cny"] / classified_amount, 2) if classified_amount > 0 else None
    )
    sell_ratio = (
        round(100.0 * sell["amount_cny"] / classified_amount, 2) if classified_amount > 0 else None
    )
    result: dict[str, Any] = {
        "buy": buy,
        "sell": sell,
        "neutral": neutral,
        "total_shares": total_shares,
        "total_amount_cny": total_amount,
        "net_amount_cny": net_amount,
        "net_ratio_pct": net_ratio,
        "buy_ratio_pct": buy_ratio,
        "sell_ratio_pct": sell_ratio,
    }
    if price_shares is not None:
        result["price_distribution"] = _summarize_price_distribution(price_shares)
    return result


def _tick_minute_end(stamp: str) -> str:
    """将 HH:MM:SS 映射到左开右闭的连续竞价分钟结束标签 HH:MM。"""
    hh, mm, ss = int(stamp[:2]), int(stamp[3:5]), int(stamp[6:8])
    if hh == 9 and mm == 30:
        return "09:31"
    if hh == 11 and mm == 30:
        return "11:30"
    if hh == 13 and mm == 0:
        return "13:01"
    if ss == 0:
        return f"{hh:02d}:{mm:02d}"
    nh, nm = divmod(hh * 60 + mm + 1, 60)
    label = f"{nh:02d}:{nm:02d}"
    if label == "11:31":
        return "11:30"
    if label == "14:58":
        return "14:57"
    return label


def summarize_tdx_ticks(
    records: Sequence[Any],
    *,
    cutoff_time: str | None = None,
    recent_windows: dict[str, tuple[str, str]] | None = None,
    include_levels: bool = False,
) -> dict[str, Any]:
    """清洗并汇总通达信分笔：剔除 bs_flag=8 虚拟竞价申报，单列 bs_flag=5 盘后成交。"""
    open_auction = _empty_side()
    close_auction = _empty_side()
    after_hours = _empty_side()
    cont_buy, cont_sell, cont_neutral = _empty_side(), _empty_side(), _empty_side()
    am_buy, am_sell, am_neutral = _empty_side(), _empty_side(), _empty_side()
    pm_buy, pm_sell, pm_neutral = _empty_side(), _empty_side(), _empty_side()
    window_buckets: dict[str, tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = {
        key: (_empty_side(), _empty_side(), _empty_side()) for key in (recent_windows or {})
    }
    cont_price_shares: dict[float, int] = {}
    am_price_shares: dict[float, int] = {}
    pm_price_shares: dict[float, int] = {}
    window_price_shares: dict[str, dict[float, int]] = {key: {} for key in (recent_windows or {})}
    excluded_indicative = 0
    traded_minutes: set[str] = set()
    uncertain_minutes: set[str] = set()
    minute_amounts: dict[str, dict[str, float]] = {}

    for row in records:
        stamp = str(row.time)
        if (
            include_levels
            and cutoff_time is not None
            and (stamp > cutoff_time or "11:30:00" < stamp < "13:00:00")
        ):
            continue
        flag = int(row.bs_flag)
        if flag == 8:
            excluded_indicative += 1
            continue
        lots = int(row.vol)
        price = round(float(row.price), 3)
        if include_levels:
            if flag == 5 or not (
                "09:25:00" <= stamp < "11:31:00" or "13:00:00" <= stamp < "15:05:00"
            ):
                continue
            if not math.isfinite(price) or price <= 0 or lots < 0:
                raise ValueError("分笔价格、手数或成交方向无效")
            if flag not in (0, 1, 2):
                uncertain_minutes.add(_tick_minute_end(stamp))
                continue
        amount = lots * SHARES_PER_LOT * price

        if flag == 5 and stamp >= "15:05:00":
            if cutoff_time is None or cutoff_time >= "15:30:00":
                _add_side(after_hours, lots, amount)
            continue
        if "09:25:00" <= stamp < "09:30:00":
            _add_side(open_auction, lots, amount)
            continue
        if "14:58:00" <= stamp <= "15:04:59":
            if cutoff_time is None or stamp <= cutoff_time or cutoff_time >= "15:00:00":
                _add_side(close_auction, lots, amount)
            continue
        if "09:30:00" <= stamp < "14:58:00":
            if cutoff_time is not None and stamp > cutoff_time:
                continue
            shares = lots * SHARES_PER_LOT
            is_morning = stamp < "12:00:00"
            if shares > 0:
                cont_price_shares[price] = cont_price_shares.get(price, 0) + shares
                session_prices = am_price_shares if is_morning else pm_price_shares
                session_prices[price] = session_prices.get(price, 0) + shares
            if flag == 0:
                _add_side(cont_buy, lots, amount)
                _add_side(am_buy if is_morning else pm_buy, lots, amount)
            elif flag == 1:
                _add_side(cont_sell, lots, amount)
                _add_side(am_sell if is_morning else pm_sell, lots, amount)
            else:
                _add_side(cont_neutral, lots, amount)
                _add_side(am_neutral if is_morning else pm_neutral, lots, amount)
            if recent_windows:
                minute_label = _tick_minute_end(stamp)
                if shares > 0:
                    traded_minutes.add(minute_label)
                    if include_levels:
                        # 按分钟直接归集，避免为每根分钟线再扫描全部分笔和分价。
                        if minute_label not in minute_amounts:
                            minute_amounts[minute_label] = {
                                "buy_cny": 0.0,
                                "sell_cny": 0.0,
                                "neutral_cny": 0.0,
                            }
                        amounts = minute_amounts[minute_label]
                        side = ("buy_cny", "sell_cny", "neutral_cny")[flag]
                        amounts[side] = round(amounts[side] + amount, 2)
                for key, (start_m, end_m) in recent_windows.items():
                    if start_m <= minute_label <= end_m:
                        wb, ws, wn = window_buckets[key]
                        if shares > 0:
                            wp = window_price_shares[key]
                            wp[price] = wp.get(price, 0) + shares
                        if flag == 0:
                            _add_side(wb, lots, amount)
                        elif flag == 1:
                            _add_side(ws, lots, amount)
                        else:
                            _add_side(wn, lots, amount)

    result: dict[str, Any] = {
        "classification_method": (
            "按通达信聚合分笔行级 bs_flag 估算"
            "（剔除 bs_flag=8 集合竞价未撮合虚拟申报，单列 bs_flag=5 盘后固定价格交易）"
        ),
        "excluded_indicative_auction_records": excluded_indicative,
        "open_auction": open_auction,
        "continuous": _finalize_continuous(cont_buy, cont_sell, cont_neutral, cont_price_shares),
        "by_session": {
            "morning": _finalize_continuous(am_buy, am_sell, am_neutral, am_price_shares),
            "afternoon": _finalize_continuous(pm_buy, pm_sell, pm_neutral, pm_price_shares),
        },
        "close_auction": close_auction,
        "after_hours_fixed_price": after_hours,
    }
    if include_levels:
        if recent_windows:
            result["by_minute"] = minute_amounts
        result["levels"] = {str(price): shares for price, shares in cont_price_shares.items()}
        result["traded_minutes"] = sorted(traded_minutes)
        result["uncertain_minutes"] = sorted(uncertain_minutes)
    if recent_windows:
        result["by_recent_window"] = {
            key: _finalize_continuous(*window_buckets[key], window_price_shares[key])
            for key in recent_windows
        }
    return result


def _to_float(value: str) -> float | None:
    text = value.strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_tencent_quote(raw: str) -> dict[str, Any]:
    """解析腾讯行情快照，提取市价、IOPV、折溢价、五档盘口与盘后固定价格字段。"""
    if '="' not in raw:
        raise ValueError("腾讯报价响应格式无效")
    payload = raw.split('="', 1)[1].split('"', 1)[0]
    fields = payload.split("~")
    if len(fields) < 40:
        raise ValueError("腾讯报价字段不完整")

    price = _to_float(fields[3])
    prev_close = _to_float(fields[4])
    opening = _to_float(fields[5])
    volume_lots = _to_float(fields[6])
    outer_lots = _to_float(fields[7])
    inner_lots = _to_float(fields[8])

    bids = []
    asks = []
    for idx in range(5):
        bp = _to_float(fields[9 + idx * 2])
        bv = _to_float(fields[10 + idx * 2])
        if bp is not None and bv is not None:
            bids.append({"price": bp, "lots": bv})
        ap = _to_float(fields[19 + idx * 2])
        av = _to_float(fields[20 + idx * 2])
        if ap is not None and av is not None:
            asks.append({"price": ap, "lots": av})

    bid_total_lots = round(sum(item["lots"] for item in bids), 2) if bids else None
    ask_total_lots = round(sum(item["lots"] for item in asks), 2) if asks else None
    order_book_imbalance_pct = None
    if bid_total_lots is not None and ask_total_lots is not None:
        book_total = bid_total_lots + ask_total_lots
        if book_total > 0:
            order_book_imbalance_pct = round(
                100.0 * (bid_total_lots - ask_total_lots) / book_total, 2
            )

    relative_spread_pct = None
    if bids and asks:
        mid = (bids[0]["price"] + asks[0]["price"]) / 2
        if mid > 0:
            relative_spread_pct = round(100.0 * (asks[0]["price"] - bids[0]["price"]) / mid, 4)

    amount_cny = None
    if "/" in fields[35]:
        parts = fields[35].split("/")
        if len(parts) >= 3:
            amount_cny = _to_float(parts[2])

    after_hours_amount_wan = _to_float(fields[58]) if len(fields) > 58 else None
    after_hours_lots = _to_float(fields[59]) if len(fields) > 59 else None
    iopv = _to_float(fields[78]) if len(fields) > 78 else None
    premium_pct = None
    if price is not None and iopv is not None and iopv > 0:
        premium_pct = round(100.0 * (price / iopv - 1.0), 4)

    return {
        "symbol": fields[2],
        "name": fields[1],
        "quote_time": fields[30],
        "price": price,
        "prev_close": prev_close,
        "open": opening,
        "high": _to_float(fields[33]),
        "low": _to_float(fields[34]),
        "volume_lots": volume_lots,
        "amount_cny": amount_cny,
        "outer_lots": outer_lots,
        "inner_lots": inner_lots,
        "iopv": iopv,
        "premium_pct": premium_pct,
        "bids": bids,
        "asks": asks,
        "bid_total_lots": bid_total_lots,
        "ask_total_lots": ask_total_lots,
        "order_book_imbalance_pct": order_book_imbalance_pct,
        "relative_spread_pct": relative_spread_pct,
        "after_hours_lots": after_hours_lots,
        "after_hours_amount_cny": (
            round(after_hours_amount_wan * 10000.0, 2)
            if after_hours_amount_wan is not None
            else None
        ),
    }


def _fetch_margin_sync(symbol: str, days: list[str]) -> dict[str, Any]:
    import akshare as ak

    is_sse = symbol.startswith("5")
    margin: dict[str, Any] = {}
    for day in days:
        compact = day.replace("-", "")
        fetched_at = datetime.now(SHANGHAI).isoformat(timespec="seconds")
        try:
            if is_sse:
                df = ak.stock_margin_detail_sse(date=compact)
                sub = df[df["标的证券代码"].astype(str) == symbol]
            else:
                df = ak.stock_margin_detail_szse(date=compact)
                code_col = "证券代码" if "证券代码" in df.columns else df.columns[0]
                sub = df[df[code_col].astype(str) == symbol]
            rows = sub.to_dict(orient="records")
            margin[day] = {
                "status": "ready" if rows else "not_disclosed",
                "fetched_at": fetched_at,
                "rows": rows,
            }
        except Exception as exc:
            margin[day] = {
                "status": "not_disclosed_or_unavailable",
                "fetched_at": fetched_at,
                "error": f"{type(exc).__name__}: {exc}",
            }
    return margin


class SupplementalSources:
    """标准量价补充交叉验证数据源。"""

    def __init__(
        self,
        settings: DataSettings,
        client: httpx.AsyncClient,
        storage: FileStorage | None = None,
    ):
        self.storage = storage
        self.settings = settings
        self.client = client
        self.requests: Counter[str] = Counter()

    async def fetch_tdx_ticks(
        self,
        symbol: str,
        day: str,
        *,
        cutoff_time: str | None = None,
        recent_windows: dict[str, tuple[str, str]] | None = None,
        feed: str | None = None,
        include_close: bool = False,
    ) -> dict[str, Any]:
        market = int(symbol.startswith("5"))
        ymd = int(day.replace("-", ""))
        failures = []
        for server in self.settings.sources.tdx.servers:
            node = hashlib.sha256(f"{server.host}:{server.port}".encode()).hexdigest()[:16]
            if feed is not None and feed != node:
                continue
            conn = TdxConnection(
                server.host, server.port, self.settings.sources.tdx.timeout_seconds
            )
            try:
                self.requests["tdx_connect"] += 1
                await conn.connect()
                records: list[Any] = []
                start = 0
                total = None
                pages = 0
                async with asyncio.timeout(self.settings.daily.timeout_seconds):
                    while True:
                        if feed is not None and pages >= TICK_PAGE_LIMIT:
                            raise ValueError("分笔页数超限")
                        cmd = AuctionTicks(market, symbol, ymd, start, 1000)
                        self.requests["tdx_tick_page"] += 1
                        pages += 1
                        page = await conn.execute(cmd)
                        if feed is not None:
                            if total is None:
                                total = cmd.total
                            if (
                                not page
                                or total != cmd.total
                                or start + len(page) > total
                                or total > TICK_PAGE_LIMIT * 1000
                            ):
                                raise ValueError("分笔分页不完整、总数变化或超限")
                        if not page:
                            break
                        records.extend(page)
                        start += len(page)
                        if start >= cmd.total:
                            break
                if feed is not None and cutoff_time is not None and not include_close:
                    records = [row for row in records if row.time <= cutoff_time]
                summary = summarize_tdx_ticks(
                    records,
                    cutoff_time=cutoff_time,
                    recent_windows=recent_windows,
                    include_levels=feed is not None,
                )
                if feed is not None:
                    summary["pages_verified"] = True
                summary.update(
                    {
                        "source": f"tdx:pytdxdata:{server.host}:{server.port}:MacTransactionCmd",
                        "fetched_at": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
                        "trade_date": day,
                        "total_records": len(records),
                    }
                )
                if include_close:
                    full = summarize_tdx_ticks(records, recent_windows=recent_windows)
                    for name in ("source", "fetched_at", "trade_date", "total_records"):
                        full[name] = summary[name]
                    summary["full_session"] = full
                return summary
            except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
                failures.append(f"{type(exc).__name__}: {exc}")
            finally:
                await conn.close()
        raise ValueError("通达信分笔拉取失败：" + "，".join(failures))

    async def fetch_order_flow_intraday(
        self,
        secid: str,
        day: str,
        *,
        cutoff_minute: str | None = None,
    ) -> dict[str, Any]:
        params = {
            "secid": secid,
            "lmt": "0",
            "klt": "1",
            "fields1": "f1,f2,f3,f7",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65",
        }
        errors = []
        for host in ("push2.eastmoney.com", "push2his.eastmoney.com"):
            url = f"https://{host}/api/qt/stock/fflow/kline/get"
            try:
                resp = await self.client.get(url, params=params)
                resp.raise_for_status()
                data = resp.json().get("data")
                klines = data.get("klines") if isinstance(data, dict) else None
                if not isinstance(klines, list):
                    raise ValueError("响应缺少资金流分钟序列")
                filtered = []
                for line in klines:
                    stamp = str(line).split(",", 1)[0]
                    parts = stamp.split(" ")
                    if len(parts) != 2 or parts[0] != day:
                        continue
                    if cutoff_minute is not None and parts[1] > cutoff_minute:
                        continue
                    filtered.append(line)
                return {
                    "source": url,
                    "fetched_at": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
                    "units": "金额元（累计值）",
                    "columns": ["北京时间", "主力", "小单", "中单", "大单", "超大单"],
                    "klines": filtered,
                    "latest": filtered[-1] if filtered else None,
                }
            except (OSError, httpx.HTTPError, ValueError) as exc:
                errors.append(f"{host}：{exc}")
        raise ValueError("东财分钟资金流获取失败：" + "；".join(errors))

    async def fetch_order_flow_daily(
        self, secid: str, *, limit: int = 10, max_date: str | None = None
    ) -> dict[str, Any]:
        url = "https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get"
        params = {
            "secid": secid,
            "lmt": str(limit),
            "klt": "101",
            "fields1": "f1,f2,f3,f7",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65",
        }
        resp = await self.client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json().get("data")
        klines = data.get("klines") if isinstance(data, dict) else None
        if not isinstance(klines, list):
            raise ValueError("东财日线资金流缺少 klines")
        if max_date is not None:
            klines = [line for line in klines if str(line).split(",", 1)[0] <= max_date]
        return {
            "source": url,
            "fetched_at": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
            "max_date": max_date,
            "units": "金额元，比例百分数",
            "columns": [
                "日期",
                "主力",
                "小单",
                "中单",
                "大单",
                "超大单",
                "主力占比",
                "小单占比",
                "中单占比",
                "大单占比",
                "超大单占比",
                "收价",
                "日涨跌幅",
            ],
            "klines": klines,
        }

    async def fetch_quote_snapshot(self, symbol: str) -> dict[str, Any]:
        prefix = "sh" if symbol.startswith("5") else "sz"
        url = f"https://qt.gtimg.cn/q={prefix}{symbol}"
        resp = await self.client.get(url)
        resp.raise_for_status()
        raw = resp.content.decode("gbk", errors="replace").strip()
        parsed = parse_tencent_quote(raw)
        return {
            "status": "ready",
            "source": url,
            "fetched_at": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
            "parsed": parsed,
            "raw": raw,
        }

    async def fetch_exchange_disclosures(self, symbol: str, days: list[str]) -> dict[str, Any]:
        if self.storage is None:
            raise ValueError("交易所披露采集需要研究存储")
        history = await share_history(
            self.storage,
            self.client,
            symbol,
            days,
            self.requests,
            refresh=True,
        )
        shares = {}
        for day in days:
            if day in history.gaps:
                reason = history.gaps[day]
                shares[day] = {
                    "status": "not_disclosed"
                    if day in history.not_disclosed
                    else "not_disclosed_or_unavailable",
                    "rows": [],
                    "error": reason,
                    "fetched_at": datetime.now(SHANGHAI).isoformat(),
                }
                continue
            item = history.observations[day][-1]
            row = {"基金代码": symbol, "基金简称": item.name, "基金份额": str(item.shares)}
            if item.source == "SSE":
                row.update({"统计日期": day, "ETF类型": item.etf_type, "序号": item.sequence})
            else:
                row["日期"] = day
            shares[day] = {
                "status": "ready",
                "fetched_at": item.fetched_at.isoformat(),
                "rows": [row],
            }
        margin = await anyio.to_thread.run_sync(_fetch_margin_sync, symbol, days)
        return {"fund_shares": shares, "margin": margin}
