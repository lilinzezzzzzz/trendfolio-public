import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from itertools import batched
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import database_time, timestamp
from app.domain.materials import DailySeries, SyncAttempt
from app.domain.portfolio import ClosingQuote
from app.models import CalendarRecord, DailyBar, MarketVersion, SyncRun
from app.schemas.market import CalendarInput, MarketImport
from app.utils.database import BaseDao


class MarketDao:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self._bars = BaseDao(model_cls=DailyBar)
        self._versions = BaseDao(model_cls=MarketVersion)
        self._calendars = BaseDao(model_cls=CalendarRecord)
        self._runs = BaseDao(model_cls=SyncRun)

    async def latest_quotes(
        self,
        symbols: list[str],
        as_of: str | None = None,
    ) -> dict[str, ClosingQuote]:
        # 持仓输入最多 50 个标的。按标的分别取截止日内最后一条 raw 行情。
        latest = (
            self._bars.select_stmt(DailyBar.symbol)
            .add_columns(func.max(DailyBar.trade_date).label("day"))
            .where(DailyBar.symbol.in_(symbols), DailyBar.adjustment == "raw")
        )
        if as_of is not None:
            latest = latest.where(DailyBar.trade_date <= as_of)
        days = latest.group_by(DailyBar.symbol).subquery()
        query = (
            self._bars.select_stmt(
                DailyBar.symbol,
                DailyBar.trade_date,
                DailyBar.close,
                DailyBar.source,
            )
            .join(
                days,
                (DailyBar.symbol == days.c.symbol) & (DailyBar.trade_date == days.c.day),
            )
            .where(DailyBar.adjustment == "raw")
        )
        return {
            symbol: ClosingQuote(day, close, source)
            for symbol, day, close, source in await self.session.execute(query)
        }

    async def replace_bars(
        self,
        symbol: str,
        data: MarketImport,
        fetched_at: str,
        request_fingerprint: str | None = None,
    ) -> None:
        await self.session.execute(delete(DailyBar).where(DailyBar.symbol == symbol))
        rows = []
        for bar in sorted(data.bars, key=lambda b: (b.trade_date, b.adjustment)):
            values = bar.model_dump(exclude={"trade_date"})
            values = {k: str(v) if isinstance(v, Decimal) else v for k, v in values.items()}
            rows.append(
                dict(
                    symbol=symbol,
                    trade_date=bar.trade_date.isoformat(),
                    source=data.source,
                    fetched_at=database_time(fetched_at),
                    **values,
                )
            )
        dao = self._bars
        # 避免整段复权样本超过 SQLite 的绑定参数上限，仍在同一写事务内完成替换。
        for start in range(0, len(rows), 500):
            await dao.insert_rows(rows=rows[start : start + 500], session=self.session)
        version = await self.session.scalar(
            self._versions.select_stmt().where(MarketVersion.symbol == symbol)
        )
        if version is None:
            row = self._versions.create(
                symbol=symbol, revision=1, request_fingerprint=request_fingerprint
            )
            await self._versions.insert(row, session=self.session)
        else:
            await self._versions.update(
                version,
                revision=version.revision + 1,
                request_fingerprint=request_fingerprint,
                session=self.session,
            )

    async def material_revisions(self, symbols: list[str], now: datetime) -> dict[str, Any]:
        datasets = {}
        attempts = {}
        cutoff = database_time(now)
        # 分批绑定标的代码，避免观察列表扩大后超过 SQLite 的单条语句参数上限。
        for batch in batched(symbols, 500, strict=False):
            versions = await self.session.scalars(
                self._versions.select_stmt().where(MarketVersion.symbol.in_(batch))
            )
            datasets.update(
                {
                    row.symbol: {
                        "revision": row.revision,
                        "request_fingerprint": row.request_fingerprint,
                    }
                    for row in versions
                }
            )
            latest = await self.session.execute(
                select(SyncRun.symbol, func.count(), func.max(SyncRun.id))
                .where(
                    SyncRun.symbol.in_(batch),
                    SyncRun.created_at <= cutoff,
                    SyncRun.deleted_at.is_(None),
                )
                .group_by(SyncRun.symbol)
            )
            attempts.update(
                {
                    symbol: {"count": count, "latest_id": str(identity)}
                    for symbol, count, identity in latest
                }
            )
        return {"datasets": datasets, "attempts": attempts}

    async def _bars_by_symbol(
        self,
        symbols: tuple[str, ...],
        adjustments: tuple[str, ...],
    ) -> dict[str, DailySeries]:
        grouped = {symbol: DailySeries() for symbol in symbols}
        query = (
            self._bars.select_stmt(
                DailyBar.symbol,
                DailyBar.trade_date,
                DailyBar.adjustment,
                DailyBar.open,
                DailyBar.high,
                DailyBar.low,
                DailyBar.close,
                DailyBar.volume,
                DailyBar.source,
                DailyBar.fetched_at,
            )
            .where(DailyBar.symbol.in_(symbols), DailyBar.adjustment.in_(adjustments))
            .order_by(DailyBar.symbol, DailyBar.trade_date)
        )
        for row in (await self.session.execute(query)).mappings():
            bar = dict(row)
            series = grouped[bar.pop("symbol")]
            bar["fetched_at"] = timestamp(bar["fetched_at"])
            records = series.raw if bar["adjustment"] == "raw" else series.qfq
            records.append(bar)
        return grouped

    async def bars(self, symbol: str, adjustment: str = "qfq") -> list[dict[str, str]]:
        series = (await self._bars_by_symbol((symbol,), (adjustment,)))[symbol]
        return series.raw if adjustment == "raw" else series.qfq

    async def daily_series(
        self,
        symbols: list[str],
        now: datetime,
    ) -> AsyncIterator[tuple[str, DailySeries]]:
        """按观察顺序读取配对日线与最近尝试。限制一次驻留的全量历史标的数。"""
        # 状态只包含每个标的一条摘要，日线可能有数千条，分别控制批次大小。
        for group in batched(symbols, 500, strict=False):
            attempts = await self._latest_attempts(group, now)
            for batch in batched(group, 8, strict=False):
                series = await self._bars_by_symbol(batch, ("raw", "qfq"))
                for symbol in batch:
                    series[symbol].latest = attempts.get(symbol)
                    yield symbol, series[symbol]

    async def calendar(self) -> CalendarInput | None:
        row = await self.session.scalar(
            self._calendars.select_stmt().where(CalendarRecord.key == "default")
        )
        return CalendarInput.model_validate(row.payload) if row else None

    async def save_calendar(self, payload: CalendarInput) -> None:
        row = await self.session.scalar(
            self._calendars.select_stmt().where(CalendarRecord.key == "default")
        )
        if row is None:
            row = self._calendars.create(key="default", payload=payload.model_dump(mode="json"))
            await self._calendars.insert(row, session=self.session)
        else:
            await self._calendars.update(
                row, payload=payload.model_dump(mode="json"), session=self.session
            )

    async def insert_sync_run(
        self,
        symbol: str,
        status: str,
        detail: str | dict[str, Any],
        created_at: str,
    ) -> None:
        encoded = json.dumps(detail, ensure_ascii=False) if isinstance(detail, dict) else detail
        row = self._runs.create(
            symbol=symbol,
            status=status,
            detail=encoded,
            created_at=database_time(created_at),
        )
        await self._runs.insert(row, session=self.session)

    async def _latest_attempts(
        self,
        symbols: tuple[str, ...],
        now: datetime,
    ) -> dict[str, SyncAttempt]:
        # 时间优先，同一时刻再按 UUID 排序。聚合阶段不携带采集详情。
        rank = func.row_number().over(
            partition_by=SyncRun.symbol,
            order_by=[SyncRun.created_at.desc(), SyncRun.id.desc()],
        )
        ranked = (
            self._runs.select_stmt(SyncRun.id)
            .add_columns(rank.label("position"))
            .where(SyncRun.symbol.in_(symbols), SyncRun.created_at <= database_time(now))
            .subquery()
        )
        ids = select(ranked.c.id).where(ranked.c.position == 1)
        query = self._runs.select_stmt(
            SyncRun.symbol,
            SyncRun.status,
            SyncRun.created_at,
            SyncRun.detail,
        ).where(SyncRun.id.in_(ids))
        return {
            symbol: SyncAttempt(status, created_at.replace(tzinfo=UTC), detail[:1500])
            for symbol, status, created_at, detail in await self.session.execute(query)
        }

    async def latest_sync_run(self, symbol: str, now: datetime) -> SyncAttempt | None:
        return (await self._latest_attempts((symbol,), now)).get(symbol)

    async def sync_runs(
        self, limit: int = 30, *, symbol: str | None = None
    ) -> list[dict[str, Any]]:
        query = self._runs.select_stmt()
        if symbol is not None:
            query = query.where(SyncRun.symbol == symbol)
        rows = await self.session.scalars(
            query.order_by(SyncRun.created_at.desc(), SyncRun.id.desc()).limit(limit)
        )
        return [
            {
                "id": str(row.id),
                "symbol": row.symbol,
                "status": row.status,
                "detail": row.detail,
                "created_at": timestamp(row.created_at),
            }
            for row in rows
        ]
