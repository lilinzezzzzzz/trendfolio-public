"""前台手动执行，同日绝对时间调度。错过的轮次不补发，行情不得跨源回退。"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from time import monotonic
from typing import Any

from app.config import SHANGHAI
from app.domain.snapshot_validation import (
    SOURCES,
    STATIC,
    SYMBOLS,
    WINDOWS,
    Attempt,
    Sample,
    Source,
    minute_labels,
    slots,
)
from app.infrastructure.snapshot_validation import ValidationArchive
from app.providers.calendar import verified_calendar
from app.providers.snapshot_validation import QuoteFailure, SnapshotSources


def local_now() -> datetime:
    return datetime.now(SHANGHAI)


def schedule(now: datetime, window: str | None) -> list[str]:
    calendar = verified_calendar(now.year)
    if now.date() not in calendar.sessions:
        return []
    windows = [window] if window else sorted(WINDOWS + STATIC)
    return [w for w in windows if now < slots(now.date(), w)[-1] + timedelta(seconds=1)]


class SnapshotValidation:
    def __init__(
        self,
        sources: SnapshotSources,
        archive: ValidationArchive,
        *,
        now: Callable[[], datetime] = local_now,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.sources = sources
        self.archive = archive
        self.now = now
        self.sleep = sleep

    async def _attempts(
        self,
        source: Source,
        symbol: str,
        planned: datetime,
    ) -> list[tuple[Attempt, dict[str, Any] | None]]:
        results = []
        for retry in (False, True):
            started = self.now()
            available = 4.5 - (started - planned).total_seconds()
            if available < 0.5 or started.date() != planned.date():
                break
            begin = monotonic()
            quote = body = error = None
            transient = False
            try:
                async with asyncio.timeout(min(2, available)):
                    quote, body = await self.sources.fetch(source, symbol)
            except TimeoutError:
                error, transient = "timeout", True
            except QuoteFailure as exc:
                error, transient = str(exc), exc.retry
            attempt = Attempt(
                source=source,
                started=started,
                received=self.now(),
                elapsed_ms=(monotonic() - begin) * 1000,
                quote=quote,
                error=error,
                retry=retry,
            )
            results.append((attempt, body))
            if not transient or retry:
                break
            await self.sleep(0.25)
        return results

    async def collect_round(self, window: str, planned: datetime) -> None:
        async with asyncio.TaskGroup() as group:
            tasks = {
                (symbol, source): group.create_task(self._attempts(source, symbol, planned))
                for symbol in SYMBOLS
                for source in SOURCES
            }
        for symbol in SYMBOLS:
            results = [row for source in SOURCES for row in tasks[symbol, source].result()]
            if sum(not attempt.retry for attempt, _ in results) != 3:
                continue
            sample = Sample(
                symbol=symbol,
                window=window,
                planned=planned,
                attempts=[attempt for attempt, _ in results],
            )
            self.archive.append(
                sample,
                {(a.source, a.retry): raw for a, raw in results if raw is not None},
            )

    async def _wait(self, target: datetime) -> None:
        while (delay := (target - self.now()).total_seconds()) > 0:
            await self.sleep(min(delay, 30))

    async def run(self, windows: list[str]) -> None:
        day = self.now().date()
        if day not in verified_calendar(day.year).sessions:
            raise ValueError("非交易日，无法采样")
        for window in windows:
            times = slots(day, window)
            collected = False
            for planned in times:
                await self._wait(planned)
                if self.now() >= planned + timedelta(seconds=1):
                    continue
                await self.collect_round(window, planned)
                collected = True
            if not collected:
                continue
            # 窗口结束后再查已完成分钟，不阻塞下一轮快照。
            await self._wait(times[-1] + timedelta(seconds=10))
            if self.now().date() != day:
                break
            labels = minute_labels(window)
            async with asyncio.TaskGroup() as group:
                tasks = {
                    (symbol, name): group.create_task(self.sources.bars(name, symbol, day, labels))
                    for symbol in SYMBOLS
                    for name in ("tdx", "eastmoney")
                }
            self.archive.save_minutes(
                window,
                {
                    symbol: {name: tasks[symbol, name].result() for name in ("tdx", "eastmoney")}
                    for symbol in SYMBOLS
                },
            )
