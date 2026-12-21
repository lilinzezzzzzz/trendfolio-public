"""验证用单次请求。共享已有行情协议，不走午间回退、行情缓存或隐式重试。"""

import asyncio
import csv
import struct
from datetime import date, datetime
from decimal import Decimal
from time import monotonic
from typing import Any

import httpx

from app.config import SHANGHAI
from app.domain.snapshot_validation import Quote, Source
from app.providers.hithink import Envelope, Series, Snapshot
from app.providers.market import sina_fields
from app.providers.volume_price import MinuteSources, etf_secid
from app.providers.volume_price_supplemental import parse_tencent_quote
from app.research_settings import DataSettings


class QuoteFailure(Exception):
    def __init__(self, category: str, *, pause: int = 0, retry: bool = False) -> None:
        super().__init__(category)
        self.pause = pause
        self.retry = retry


def decode(
    source: Source,
    symbol: str,
    raw: bytes,
) -> tuple[Quote, dict[str, Any]]:
    """仅留存报价字段。同花顺快照时间允许超前，以便单列时钟异常。"""
    if source == "hithink":
        envelope = Envelope.model_validate_json(raw)
        if envelope.code:
            pause = 86400 if 1000 <= envelope.code < 3000 else 0
            raise QuoteFailure(
                f"business_{envelope.code}",
                pause=60 if envelope.code == 4001 else pause,
                retry=envelope.code in (5001, 5002, 5003),
            )
        series = Series[Snapshot].model_validate(envelope.data)
        if len(series.item) != 1 or series.item[0].thscode != symbol + ".SH":
            raise QuoteFailure("identity")
        row = series.item[0]
        if row.volume is None or row.prev_price is None:
            raise QuoteFailure("missing_fields")
        quote = Quote(
            timestamp=datetime.fromtimestamp(series.timestamp / 1000, SHANGHAI),
            price=row.last_price,
            previous=row.prev_price,
            opening=row.open_price,
            high=row.high_price,
            low=row.low_price,
            shares=row.volume,
            amount=row.turnover,
        )
        return quote, series.model_dump(mode="json")
    text = raw.decode("gb18030").strip()
    if source == "tencent":
        parsed = parse_tencent_quote(text)
        if parsed["symbol"] != symbol or not text.startswith(f'v_sh{symbol}="'):
            raise QuoteFailure("identity")
        stamp = datetime.strptime(parsed["quote_time"], "%Y%m%d%H%M%S")
        quote = Quote(
            timestamp=stamp.replace(tzinfo=SHANGHAI),
            price=parsed["price"],
            previous=parsed["prev_close"],
            opening=parsed["open"] or None,
            high=parsed["high"] or None,
            low=parsed["low"] or None,
            shares=Decimal(str(parsed["volume_lots"])) * 100,
            amount=parsed["amount_cny"],
        )
    else:
        fields = sina_fields(text, symbol)
        stamp = datetime.strptime(f"{fields[30]} {fields[31]}", "%Y-%m-%d %H:%M:%S")
        quote = Quote.model_validate(
            {
                "timestamp": stamp.replace(tzinfo=SHANGHAI),
                "price": fields[3],
                "previous": fields[2],
                "opening": Decimal(fields[1]) or None,
                "high": Decimal(fields[4]) or None,
                "low": Decimal(fields[5]) or None,
                "shares": fields[8],
                "amount": fields[9],
            }
        )
    return quote, {"response": text}


class SnapshotSources:
    def __init__(
        self,
        settings: DataSettings,
        client: httpx.AsyncClient,
        minutes: MinuteSources,
        key: str,
    ) -> None:
        self.settings = settings
        self.client = client
        self.minutes = minutes
        self._key = key
        self._resume: dict[Source, float] = {}

    async def fetch(self, source: Source, symbol: str) -> tuple[Quote, dict[str, Any]]:
        if monotonic() < self._resume.get(source, 0):
            raise QuoteFailure("cooldown")
        config = self.settings.sources
        headers = {}
        if source == "hithink":
            url = f"{config.hithink.base_url}/api/fund/market/snapshot?thscode={symbol}.SH"
            headers["X-api-key"] = self._key
        elif source == "sina":
            url = config.sina.url_template.replace("{symbol}", "sh" + symbol)
            headers["Referer"] = config.sina.referer
        else:
            url = f"https://qt.gtimg.cn/q=sh{symbol}"
        try:
            async with self.client.stream("GET", url, headers=headers) as response:
                status = response.status_code
                if status != 200:
                    after = response.headers.get("Retry-After")
                    pause = 60 if status == 429 else 0
                    if after:
                        pause = int(after) if after.isdigit() and len(after) <= 5 else 86400
                    if status == 429:
                        pause = max(pause, 1)
                    if status in (401, 403):
                        pause = 86400
                    raise QuoteFailure(
                        f"http_{status}",
                        pause=pause,
                        retry=not pause and status in (500, 502, 503, 504),
                    )
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > 65536:
                        raise QuoteFailure("oversized")
                return decode(source, symbol, bytes(body))
        except QuoteFailure as exc:
            if exc.pause:
                self._resume[source] = max(self._resume.get(source, 0), monotonic() + exc.pause)
            raise
        except httpx.TimeoutException as exc:
            raise QuoteFailure("timeout", retry=True) from exc
        except httpx.HTTPError as exc:
            raise QuoteFailure("network", retry=True) from exc
        except ValueError, ArithmeticError, OSError, TypeError, IndexError, csv.Error:
            raise QuoteFailure("invalid_payload") from None

    async def bars(
        self,
        source: str,
        symbol: str,
        day: date,
        labels: list[str],
    ) -> dict[str, Any]:
        key = day.isoformat()
        try:
            async with asyncio.timeout(15):
                if source == "tdx":
                    result = await self.minutes.tdx(symbol, [key], sorted({"09:31", *labels}))
                else:
                    result = await self.minutes.eastmoney(
                        etf_secid(symbol), [key], labels, trends=True
                    )
            rows = result["sessions"][key]
            evidence: dict[str, Any] = {
                "source": result["source"],
                "fetched_at": result["fetched_at"],
                "bars": {label: rows[label] for label in labels if label in rows},
                "gap": result.get("source_gaps", {}).get(key),
                "feed": result.get("feed"),
            }
            if source == "tdx" and "11:30" in evidence["bars"] and "lunch_label_checks" in result:
                correction = result["lunch_label_checks"].get(key)
                label: dict[str, object] = {
                    "tdx_original_label": "11:30",
                    "effective_label": "11:30",
                }
                if correction is not None:
                    label.update(
                        tdx_original_label=correction["tdx_original_label"],
                        confirmed_by="eastmoney",
                        confirmation=correction["confirmation"],
                    )
                evidence["tdx_label"] = label
            return evidence
        except (
            OSError,
            httpx.HTTPError,
            ValueError,
            RuntimeError,
            KeyError,
            struct.error,
            TypeError,
        ):
            return {"error": "minute_unavailable", "bars": {}}
