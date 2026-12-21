"""按单个 ETF 查询补充行情，不写入主源行情批次。"""

import re
from datetime import date, datetime, timedelta
from typing import Literal

from app.config import SHANGHAI
from app.domain.market_time import daily_cutoff
from app.errors import DomainError
from app.providers.hithink import HithinkProvider
from app.providers.market import MarketDataProvider
from app.schemas.market import BarInput

type Operation = Literal["snapshot", "nav", "daily", "compare"]


def daily_window(now: datetime) -> tuple[date, date]:
    end = daily_cutoff(now)
    return end - timedelta(days=13), end


class HithinkService:
    def __init__(self, provider: HithinkProvider, primary: MarketDataProvider) -> None:
        self.provider = provider
        self.primary = primary

    async def query(
        self, operation: Operation, code: str, *, now: datetime | None = None
    ) -> dict[str, object]:
        if not re.fullmatch(r"5[0-9]{5}\.SH|1[0-9]{5}\.SZ", code):
            raise DomainError("请使用完整场内 ETF 代码，例如 588170.SH")
        result: dict[str, object] = {
            "source": "同花顺金融数据 API",
            "thscode": code,
            "operation": operation,
            "timezone": "Asia/Shanghai",
        }
        if operation == "snapshot":
            quote, timestamp, fingerprint, fetched = await self.provider.snapshot(code)
            result["snapshot_time"] = timestamp.isoformat()
            result["quote"] = quote.model_dump(mode="json")
        elif operation == "nav":
            value, day, fingerprint, fetched = await self.provider.nav(code)
            result["nav_date"] = day.isoformat()
            result["nav"] = value.model_dump(mode="json", exclude={"nav_date"})
        elif operation in ("daily", "compare"):
            now = now or datetime.now(SHANGHAI)
            start, end = daily_window(now)
            bars, fingerprint, fetched = await self.provider.daily(code, start, end)
            result["window"] = [start.isoformat(), end.isoformat()]
            result["bars"] = [bars[d].model_dump(mode="json") for d in sorted(bars)]
            if operation == "compare":
                primary = await self.primary.daily(code[:6], now)
                result["primary"] = primary.source
                result["comparison"] = compare_prices(bars, primary.bars, start, end)
        else:
            raise DomainError("不支持的同花顺查询")
        result["request_fingerprint"] = fingerprint
        result["fetched_at"] = fetched.isoformat()
        return result


def compare_prices(
    bars: dict[date, BarInput],
    reference: list[BarInput],
    start: date,
    end: date,
) -> dict[str, object]:
    """只核对同日同口径价格，成交量差异单列。"""
    other: dict[date, BarInput] = {}
    for bar in reference:
        if bar.adjustment == "qfq" and start <= bar.trade_date <= end:
            if bar.trade_date in other:
                raise DomainError("主源前复权日期重复")
            other[bar.trade_date] = bar
    common = sorted(bars.keys() & other.keys())
    differences = []
    volume = {}
    for day in common:
        for field in ("open", "high", "low", "close"):
            left = getattr(bars[day], field)
            right = getattr(other[day], field)
            if left != right:
                differences.append(
                    {
                        "date": day.isoformat(),
                        "field": field,
                        "hithink": str(left),
                        "primary": str(right),
                    }
                )
        delta = bars[day].volume - other[day].volume
        if delta:
            volume[day.isoformat()] = {
                "hithink": str(bars[day].volume),
                "primary": str(other[day].volume),
            }
    return {
        "compared_prices": len(common) * 4,
        "prices_match": bool(common) and bars.keys() == other.keys() and not differences,
        "missing_primary": [str(d) for d in sorted(bars.keys() - other.keys())],
        "missing_hithink": [str(d) for d in sorted(other.keys() - bars.keys())],
        "price_differences": differences,
        "volume_differences_native_units": volume,
    }
