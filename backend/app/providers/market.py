"""行情源适配；调用方注入配置和子进程执行器。"""

import asyncio
import csv
import json
import re
import sys
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime, time, timedelta
from subprocess import CompletedProcess
from typing import Any, Literal

import httpx

from app.config import SHANGHAI
from app.domain.market_time import daily_cutoff
from app.errors import CollectionError, DomainError
from app.research_settings import DataSettings
from app.schemas.market import MarketImport
from app.schemas.workflow import IntradayInput


def sina_fields(body: str, symbol: str) -> list[str]:
    code = ("sh" if symbol.startswith("5") else "sz") + symbol
    found = re.search(rf'var hq_str_{re.escape(code)}="([^"\n]*)";', body)
    if not found:
        raise DomainError("备用行情缺少对应证券代码")
    fields = next(csv.reader([found.group(1)]))
    if len(fields) not in {33, 34} or fields[32] != "00":
        raise DomainError("备用行情字段或交易状态不符合已核实格式")
    return fields


def parse_sina_quote(
    body: str,
    symbol: str,
    fetched_at: datetime,
    *,
    source: str = "sina:https://hq.sinajs.cn:raw_quote",
) -> dict[str, Any]:
    """按行情源返回的代码、日期和时间解析；时间表示报价发布时点。"""
    fields = sina_fields(body, symbol)
    timestamp = datetime.fromisoformat(f"{fields[30]}T{fields[31]}").replace(tzinfo=SHANGHAI)
    data = IntradayInput(
        symbol=symbol,
        price=fields[3],
        as_of=timestamp,
        fetched_at=fetched_at,
        adjustment="raw",
        final_daily_bar=False,
        source=source,
        timestamp_kind="provider_quote_time",
    )
    return data.model_dump(mode="json")


class MarketDataProvider:
    def __init__(
        self,
        settings: DataSettings,
        runner: Callable[[Sequence[str], float], Awaitable[CompletedProcess[str]]],
    ) -> None:
        self._settings = settings
        self._runner = runner

    async def daily(self, symbol: str, now: datetime) -> MarketImport:
        settings = self._settings.daily
        end = daily_cutoff(now)
        start = end - timedelta(days=settings.history_lookback_days)
        tdx = self._settings.sources.tdx
        eastmoney = self._settings.sources.eastmoney
        command = [
            sys.executable,
            "-m",
            {
                "eastmoney": "app.providers.akshare_worker",
                "tdx": "app.providers.tdx_worker",
            }[settings.source],
            symbol,
            start.strftime("%Y%m%d"),
            end.strftime("%Y%m%d"),
            "--interface",
            tdx.interface if settings.source == "tdx" else eastmoney.daily_interface,
        ]
        timeout = settings.timeout_seconds
        if settings.source == "tdx":
            command.extend(["--connection", tdx.model_dump_json(exclude={"interface"})])
        else:
            timeout = min(timeout, eastmoney.timeout_seconds)
        try:
            completed = await self._runner(command, timeout)
        except TimeoutError as exc:
            raise CollectionError(
                f"日线来源 {settings.source} 采集超时（本次预算{timeout}秒）", retryable=True
            ) from exc
        if completed.returncode:
            message = completed.stderr.strip()[-1200:] or "行情采集进程失败"
            retryable = False
            try:
                error = json.loads(completed.stderr.strip().splitlines()[-1])
                message = str(error["error"])
                retryable = error.get("retryable") is True
            except ValueError, KeyError, IndexError, TypeError:
                pass
            raise CollectionError(message, retryable=retryable)
        data = MarketImport.model_validate_json(completed.stdout)
        return data

    async def sina_snapshot(self, symbol: str) -> dict[str, Any]:
        code = ("sh" if symbol.startswith("5") else "sz") + symbol
        settings = self._settings.sources.sina
        url = settings.url_template.replace("{symbol}", code)
        async with (
            httpx.AsyncClient(
                timeout=settings.timeout_seconds,
                headers={"Referer": settings.referer},
            ) as client,
            client.stream("GET", url) as response,
        ):
            response.raise_for_status()
            content = bytearray()
            async for chunk in response.aiter_bytes():
                content.extend(chunk)
                if len(content) > 16000:
                    raise DomainError("备用行情响应超过16KB，停止解析")
        return parse_sina_quote(
            content.decode("gb18030"),
            symbol,
            datetime.now(SHANGHAI),
            source=f"sina:{url}:raw_quote",
        )

    async def _source_snapshot(
        self, source: Literal["eastmoney", "sina"], symbol: str, now: datetime
    ) -> dict[str, Any]:
        if source == "sina":
            return await self.sina_snapshot(symbol)
        settings = self._settings.sources.eastmoney
        completed = await self._runner(
            [
                sys.executable,
                "-m",
                "app.providers.session_worker",
                symbol,
                now.date().isoformat(),
                "--interface",
                settings.intraday_interface,
            ],
            min(settings.timeout_seconds, self._settings.intraday.timeout_seconds),
        )
        if completed.returncode:
            raise DomainError(completed.stderr.strip()[-500:] or "午间采集进程失败")
        return IntradayInput.model_validate_json(completed.stdout).model_dump(mode="json")

    @staticmethod
    def _checked_snapshot(payload: dict[str, Any], symbol: str, now: datetime) -> dict[str, Any]:
        data = IntradayInput.model_validate(payload)
        if data.symbol != symbol:
            raise DomainError("午间报价代码校验失败")
        timestamp = data.as_of.astimezone(SHANGHAI)
        end = time(11, 31) if data.timestamp_kind == "minute_bar_end" else time(13)
        if timestamp.date() != now.date() or not time(11, 25) <= timestamp.time() < end:
            raise DomainError("午间数据日期或时间窗口不合格")
        return data.model_dump(mode="json")

    async def snapshot(self, symbol: str, now: datetime) -> dict[str, Any]:
        try:
            async with asyncio.timeout(self._settings.intraday.timeout_seconds):
                return await self._snapshot_with_fallback(symbol, now)
        except TimeoutError as exc:
            raise DomainError(
                f"午间快照超过总预算（{self._settings.intraday.timeout_seconds}秒）"
            ) from exc

    async def _snapshot_with_fallback(self, symbol: str, now: datetime) -> dict[str, Any]:
        settings = self._settings.intraday
        primary = settings.source
        try:
            return self._checked_snapshot(
                await self._source_snapshot(primary, symbol, now), symbol, now
            )
        except (httpx.HTTPError, OSError, ValueError, TimeoutError) as exc:
            primary_error = str(exc)[-500:]
        if settings.fallback_source == "none":
            raise DomainError(f"午间主来源 {primary} 失败，配置未启用备用报价：{primary_error}")
        try:
            result = self._checked_snapshot(
                await self._source_snapshot(settings.fallback_source, symbol, now), symbol, now
            )
            result["collection_notes"] = [
                f"午间主来源 {primary} 不可用，"
                f"按配置改用 {settings.fallback_source}：{primary_error}"
            ]
            return result
        except (httpx.HTTPError, OSError, ValueError) as exc:
            raise DomainError(
                f"午间主来源 {primary} 失败：{primary_error}；备用报价失败：{exc}"
            ) from exc
