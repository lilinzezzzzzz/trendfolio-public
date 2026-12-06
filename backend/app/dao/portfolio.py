from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import database_time
from app.models import Baseline, HoldingsSnapshot, LedgerEntry, Preference
from app.schemas import BaselineInput, EntryInput, PreferencesInput
from app.schemas.portfolio import HoldingsSnapshotInput
from app.utils.database import BaseDao


class PortfolioDao:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self._baselines = BaseDao(model_cls=Baseline)
        self._snapshots = BaseDao(model_cls=HoldingsSnapshot)
        self._entries = BaseDao(model_cls=LedgerEntry)
        self._preferences = BaseDao(model_cls=Preference)

    async def has_baseline(self) -> bool:
        return (
            await self.session.scalar(
                self._baselines.select_stmt(Baseline.id).where(Baseline.key == "default")
            )
            is not None
        )

    async def get_baseline(self) -> BaselineInput | None:
        row = await self.session.scalar(
            self._baselines.select_stmt().where(Baseline.key == "default")
        )
        return BaselineInput.model_validate(row.payload) if row else None

    async def insert_baseline(self, baseline: BaselineInput, created_at: str) -> None:
        row = self._baselines.create(
            key="default",
            payload=baseline.model_dump(mode="json"),
            created_at=database_time(created_at),
        )
        await self._baselines.insert(row, session=self.session)

    async def latest_holdings_snapshot(self) -> HoldingsSnapshot | None:
        return await self.session.scalar(
            self._snapshots.select_stmt()
            .order_by(HoldingsSnapshot.confirmed_at.desc(), HoldingsSnapshot.id.desc())
            .limit(1)
        )

    async def snapshot_by_request(self, request_id: str) -> HoldingsSnapshot | None:
        return await self.session.scalar(
            self._snapshots.select_stmt().where(HoldingsSnapshot.request_id == request_id)
        )

    async def insert_holdings_snapshot(
        self,
        data: HoldingsSnapshotInput,
        confirmed_at: str,
    ) -> HoldingsSnapshot:
        covered = await self.session.scalar(select(func.max(LedgerEntry.sequence)))
        row = self._snapshots.create(
            request_id=data.request_id,
            payload=data.model_dump(mode="json"),
            covered_ledger_sequence=covered or 0,
            confirmed_at=database_time(confirmed_at),
        )
        await self._snapshots.insert(row, session=self.session)
        return row

    async def entries(self, *, newest_first: bool = False) -> list[LedgerEntry]:
        ordering = (
            (LedgerEntry.occurred_at.desc(), LedgerEntry.sequence.desc())
            if newest_first
            else (LedgerEntry.occurred_at, LedgerEntry.sequence)
        )
        return list(await self.session.scalars(self._entries.select_stmt().order_by(*ordering)))

    async def recent_entries(self, limit: int) -> list[LedgerEntry]:
        return list(
            await self.session.scalars(
                self._entries.select_stmt().order_by(LedgerEntry.sequence.desc()).limit(limit)
            )
        )

    async def entry_by_request(self, request_id: str) -> LedgerEntry | None:
        return await self.session.scalar(
            self._entries.select_stmt().where(LedgerEntry.request_id == request_id)
        )

    async def new_entry(self, data: EntryInput, created_at: str) -> LedgerEntry:
        # 调用方已经持有 BEGIN IMMEDIATE；分配与写入在同一写事务内。
        sequence = (await self.session.scalar(select(func.max(LedgerEntry.sequence))) or 0) + 1
        return self._entries.create(
            **data.model_dump(exclude={"occurred_at", "unit_price"}),
            sequence=sequence,
            occurred_at=database_time(data.occurred_at),
            unit_price=format(data.unit_price, "f"),
            created_at=database_time(created_at),
        )

    async def insert_entry(self, entry: LedgerEntry) -> None:
        await self._entries.insert(entry, session=self.session)

    async def preferences(self) -> dict[str, Any] | None:
        row = await self.session.scalar(
            self._preferences.select_stmt().where(Preference.key == "default")
        )
        return dict(row.payload) if row else None

    async def save_preferences(self, payload: PreferencesInput, updated_at: str) -> None:
        row = await self.session.scalar(
            self._preferences.select_stmt().where(Preference.key == "default")
        )
        if row is None:
            row = self._preferences.create(key="default", payload=payload.model_dump(mode="json"))
            await self._preferences.insert(row, session=self.session)
        else:
            await self._preferences.update(
                row, payload=payload.model_dump(mode="json"), session=self.session
            )
