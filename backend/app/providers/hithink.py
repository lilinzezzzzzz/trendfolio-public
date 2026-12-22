"""同花顺场内基金只读接口。仅向配置限定的官方端点发送密钥。"""

import asyncio
import hashlib
import json
import tomllib
from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, Field, StrictInt

from app.config import SHANGHAI
from app.errors import DomainError
from app.research_settings import HithinkSettings
from app.schemas.market import BarInput

type Price = Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=8)]
type Amount = Annotated[Decimal, Field(ge=0, max_digits=26, decimal_places=6)]


class Snapshot(BaseModel):
    thscode: str
    last_price: Price
    prev_price: Price | None
    open_price: Price | None
    high_price: Price | None
    low_price: Price | None
    volume: Amount | None
    turnover: Amount | None


class NetValue(BaseModel):
    thscode: str | None = Field(default=None, exclude=True)
    nav_date: StrictInt
    unit_nav: Price
    adj_nav: Price | None


class Daily(BaseModel):
    date_ms: StrictInt
    open_price: Price
    high_price: Price
    low_price: Price
    close_price: Price
    volume: Amount


class Series[T](BaseModel):
    timestamp: StrictInt
    item: list[T] = Field(min_length=1)


class NavSeries(Series[NetValue]):
    thscode: str | None = None


class History(Series[Daily]):
    thscode: str
    interval: Literal["1d"]
    adjust: None


class Envelope(BaseModel):
    code: StrictInt
    # 先按业务码处理错误。成功的 data 再由对应端点模型严格校验。
    data: object = None
    thscode: object = None


def etf_thscode(symbol: str) -> str:
    return symbol + (".SH" if symbol.startswith("5") else ".SZ")


def load_hithink_key(settings: HithinkSettings) -> str:
    if not settings.enabled:
        raise DomainError("同花顺来源已关闭")
    try:
        with settings.credentials_path().open("rb") as stream:
            key = tomllib.load(stream)["hithink"]["api_key"]
    except OSError, ValueError, KeyError, TypeError:
        raise DomainError("无法读取同花顺凭据，请检查 [hithink].api_key") from None
    if not isinstance(key, str) or not key.isascii() or not key.isprintable() or not key.strip():
        raise DomainError("同花顺凭据格式无效")
    return key.strip()


def _instant(ms: int, fetched: datetime) -> datetime:
    if not 946684800000 <= ms <= int(fetched.timestamp() * 1000):
        raise DomainError("同花顺时间戳异常")
    return datetime.fromtimestamp(ms / 1000, SHANGHAI)


def _midnight(day: date) -> str:
    return str(int(datetime.combine(day, time.min, SHANGHAI).timestamp()) * 1000)


class HithinkProvider:
    def __init__(self, settings: HithinkSettings) -> None:
        self.settings = settings

    async def snapshot(self, code: str) -> tuple[Snapshot, datetime, str, datetime]:
        quotes, fingerprint, fetched = await self._fetch(
            "market/snapshot",
            {"thscode": code},
            Series[Snapshot],
        )
        if len(quotes.item) != 1 or quotes.item[0].thscode != code:
            raise DomainError("同花顺快照代码或数量不符")
        return quotes.item[0], _instant(quotes.timestamp, fetched), fingerprint, fetched

    async def nav(self, code: str) -> tuple[NetValue, date, str, datetime]:
        values, fingerprint, fetched = await self._fetch(
            "performance/nav",
            {"thscode": code, "nav_type": "unit,adj"},
            NavSeries,
        )
        if len(values.item) != 1:
            raise DomainError("同花顺最新净值记录数量异常")
        value = values.item[0]
        # 单标的净值接口允许省略代码，任何显式返回的身份都须与请求一致。
        for record in (values, value):
            if "thscode" in record.model_fields_set and record.thscode != code:
                raise DomainError("同花顺净值代码不符")
        return value, _instant(value.nav_date, fetched).date(), fingerprint, fetched

    async def daily(
        self,
        code: str,
        start: date,
        end: date,
    ) -> tuple[dict[date, BarInput], str, datetime]:
        params = {"thscode": code}
        params.update(interval="1d", start=_midnight(start), end=_midnight(end))
        history, fingerprint, fetched = await self._fetch(
            "market/historical",
            params,
            History,
        )
        if history.thscode != code:
            raise DomainError("同花顺日线代码不符")
        bars: dict[date, BarInput] = {}
        for row in history.item:
            day = _instant(row.date_ms, fetched).date()
            if not start <= day <= end or day in bars:
                raise DomainError("同花顺日线日期越界或重复")
            try:
                bars[day] = BarInput(
                    trade_date=day,
                    adjustment="qfq",
                    open=row.open_price,
                    high=row.high_price,
                    low=row.low_price,
                    close=row.close_price,
                    volume=row.volume,
                )
            except ValueError:
                raise DomainError("同花顺日线价格关系或成交量异常") from None
        return bars, fingerprint, fetched

    async def _fetch[T: BaseModel](
        self,
        path: str,
        params: dict[str, str],
        model: type[T],
    ) -> tuple[T, str, datetime]:
        config = self.settings
        if not config.enabled:
            raise DomainError("同花顺来源已关闭")
        url = f"{config.base_url}/api/fund/{path}"
        fingerprint = hashlib.sha256(json.dumps([url, params], sort_keys=True).encode()).hexdigest()
        key = await asyncio.to_thread(load_hithink_key, config)
        async with httpx.AsyncClient(timeout=config.timeout_seconds, trust_env=False) as client:
            for attempt in range(config.max_attempts):
                delay = config.retry_backoff_seconds * 2**attempt
                try:
                    async with (
                        asyncio.timeout(config.timeout_seconds),
                        client.stream(
                            "GET", url, params=params, headers={"X-api-key": key}
                        ) as response,
                    ):
                        status = response.status_code
                        if status == 200:
                            raw = bytearray()
                            async for chunk in response.aiter_bytes():
                                raw.extend(chunk)
                                if len(raw) > 512_000:
                                    raise DomainError("同花顺响应过大")
                            envelope = Envelope.model_validate_json(raw)
                            if envelope.code == 0:
                                if (
                                    "thscode" in envelope.model_fields_set
                                    and envelope.thscode != params["thscode"]
                                ):
                                    raise DomainError("同花顺响应代码不符")
                                return (
                                    model.model_validate(envelope.data),
                                    fingerprint,
                                    datetime.now(SHANGHAI),
                                )
                            error = f"业务码 {envelope.code}"
                            if envelope.code not in (4001, 5001, 5002, 5003):
                                break
                        else:
                            error = f"HTTP {status}"
                            if status not in (429, 500, 502, 503, 504):
                                break
                        retry = response.headers.get("Retry-After")
                        if retry:
                            if not retry.isdecimal() or len(retry) > 2 or int(retry) > 30:
                                break
                            delay = max(delay, int(retry))
                except DomainError:
                    raise
                except ValueError:
                    raise DomainError(f"同花顺 {path} 数据缺失或格式错误") from None
                except httpx.HTTPError, TimeoutError:
                    error = "网络异常或超时"
                if attempt + 1 < config.max_attempts:
                    await asyncio.sleep(delay)
        raise DomainError(f"同花顺 {path} 请求失败（{error}）")
