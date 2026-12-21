"""显式补取同花顺证据，离线准备时仅与当前冻结的前复权日线核对。"""

import asyncio
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from pydantic import AwareDatetime, Field

from app.config import SHANGHAI
from app.domain.market_time import expected_session
from app.errors import DomainError
from app.infrastructure.research_archive import ResearchArchive
from app.schemas.common import StrictModel
from app.schemas.market import BarInput, CalendarInput
from app.schemas.target_research import HithinkSummary
from app.services.hithink import HithinkService, compare_prices, daily_window


class Receipt(StrictModel):
    source: Literal["同花顺金融数据 API"]
    thscode: str
    timezone: Literal["Asia/Shanghai"]
    fetched_at: AwareDatetime
    request_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


class NavValues(StrictModel):
    unit_nav: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    adj_nav: Decimal | None = Field(gt=0, max_digits=20, decimal_places=8)


class NavReceipt(Receipt):
    operation: Literal["nav"]
    nav_date: date
    nav: NavValues


class DailyReceipt(Receipt):
    operation: Literal["daily"]
    window: tuple[date, date]
    bars: list[BarInput] = Field(min_length=1, max_length=14)


class Supplement(StrictModel):
    nav: NavReceipt | None = None
    daily: DailyReceipt | None = None
    errors: dict[Literal["nav", "daily", "cache"], str] = Field(default_factory=dict)

    def has_future_receipt(self, now: datetime) -> bool:
        return any(item.fetched_at > now for item in (self.nav, self.daily) if item)


def _code(symbol: str) -> str:
    return symbol + (".SH" if symbol.startswith("5") else ".SZ")


class ResearchSupplement:
    def __init__(self, service: HithinkService, archive: ResearchArchive) -> None:
        self.service = service
        self.archive = archive

    def read(self, symbol: str, now: datetime) -> Supplement | None:
        if not self.service.provider.settings.enabled or not re.fullmatch("[15][0-9]{5}", symbol):
            return None
        item = self._cached(symbol, *daily_window(now))
        return None if item and item.has_future_receipt(now) else item

    def _cached(self, symbol: str, start: date, end: date) -> Supplement | None:
        try:
            data = self.archive.hithink_cache(symbol, end)
            if data is None:
                return None
            saved = Supplement.model_validate(data)
            for receipt in (saved.nav, saved.daily):
                if receipt is None:
                    continue
                if receipt.thscode != _code(symbol):
                    raise ValueError
            if saved.nav and saved.nav.nav_date > end:
                raise ValueError
            if saved.daily:
                bars = saved.daily.bars
                if (
                    saved.daily.window != (start, end)
                    or len({bar.trade_date for bar in bars}) != len(bars)
                    or any(
                        bar.adjustment != "qfq" or not start <= bar.trade_date <= end
                        for bar in bars
                    )
                ):
                    raise ValueError
            return saved
        except OSError, ValueError:
            return Supplement(errors={"cache": "同花顺缓存不可用，请重新补取"})

    async def refresh(
        self,
        symbol: str,
        now: datetime | None,
        *,
        force: bool,
        calendar: CalendarInput,
    ) -> dict[str, str]:
        """两项独立重试。按截止日复用成功结果，滞后资料一小时后再查。"""
        if not re.fullmatch("[15][0-9]{5}", symbol):
            return {"cache": "同花顺不支持此代码"}
        try:
            async with self.archive.data_lock("hithink", symbol):
                # 等锁期间可能写入新证据或跨过 15:15。显式研究时点不随等待推进。
                now = now or datetime.now(SHANGHAI)
                start, end = daily_window(now)
                expected, _ = expected_session(calendar, now)
                item = self._cached(symbol, start, end) or Supplement()
                if item.has_future_receipt(now):
                    return {"cache": "已有补充证据晚于研究时点，保留原记录"}
                item.errors.pop("cache", None)
                changed = False
                for kind in ("nav", "daily"):
                    prior = item.nav if kind == "nav" else item.daily
                    if prior and not force and kind not in item.errors:
                        latest = (
                            prior.nav_date
                            if isinstance(prior, NavReceipt)
                            else max(bar.trade_date for bar in prior.bars)
                        )
                        if latest.isoformat() == expected or now - prior.fetched_at < timedelta(
                            hours=1
                        ):
                            continue
                    changed = True
                    try:
                        result = await self.service.query(kind, _code(symbol), now=now)
                        if kind == "nav":
                            nav = NavReceipt.model_validate(result)
                            if nav.nav_date > end:
                                raise DomainError("净值日期晚于研究截止日")
                            item.nav = nav
                        else:
                            item.daily = DailyReceipt.model_validate(result)
                    except asyncio.CancelledError as cancelled:
                        item.errors[kind] = "请求中断，需重新补取"
                        try:
                            self.archive.save_hithink_cache(
                                symbol, end, item.model_dump(mode="json")
                            )
                        except OSError as exc:
                            raise cancelled from exc
                        raise
                    except DomainError as exc:
                        item.errors[kind] = str(exc)
                    except ValueError:
                        item.errors[kind] = "同花顺证据格式异常"
                    else:
                        item.errors.pop(kind, None)
                if changed:
                    self.archive.save_hithink_cache(symbol, end, item.model_dump(mode="json"))
                return dict(item.errors)
        except OSError:
            return {"cache": "同花顺缓存写入失败或锁超时"}


def research_evidence(
    item: Supplement,
    rows: list[dict[str, Any]],
    expected: str | None,
) -> dict[str, Any]:
    result = item.model_dump(mode="json")
    labels = {"nav": "净值", "daily": "日线", "cache": "缓存"}
    warnings = [
        f"同花顺{labels[kind]}补取失败（{reason}），已有数据仅供追溯"
        for kind, reason in item.errors.items()
    ]
    if item.nav and not expected:
        warnings.append("日历不足，无法核实净值是否对应最近已收盘交易日")
    if item.nav and expected and item.nav.nav_date.isoformat() != expected:
        warnings.append("净值适用日与最近已收盘交易日不同，不能作为同日净值")
    if item.daily:
        start, end = item.daily.window
        reference = [
            BarInput.model_validate({key: row[key] for key in BarInput.model_fields})
            for row in rows
            if start.isoformat() <= row["trade_date"] <= end.isoformat()
        ]
        bars = {bar.trade_date: bar for bar in item.daily.bars}
        comparison = compare_prices(bars, reference, start, end)
        result["comparison"] = comparison
        if not comparison["prices_match"]:
            warnings.append("前复权价格或日期不一致，或无共同样本，请核对两源日线")
        if not expected or date.fromisoformat(expected) not in bars:
            warnings.append("同花顺日线未核实最近已收盘交易日")
    result["warnings"] = warnings
    return result


def summarize_hithink(supplement: dict[str, Any]) -> HithinkSummary:
    nav = supplement["nav"] or {}
    daily = supplement["daily"] or {}
    comparison = supplement.get("comparison", {})
    return HithinkSummary(
        nav_date=nav.get("nav_date"),
        unit_nav=nav.get("nav", {}).get("unit_nav"),
        adj_nav=nav.get("nav", {}).get("adj_nav"),
        nav_fetched_at=nav.get("fetched_at"),
        daily_fetched_at=daily.get("fetched_at"),
        window=daily.get("window"),
        compared_prices=comparison.get("compared_prices", 0),
        prices_match=comparison.get("prices_match"),
    )


def supplement_summary(context: dict[str, Any]) -> dict[str, Any]:
    return {
        symbol: {
            **summarize_hithink(item).model_dump(mode="json"),
            "warnings": item["warnings"],
        }
        for symbol, item in context.get("hithink", {}).items()
    }
