"""研究列表持久化；软删除仅移出观察，不删除历史行情。"""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import database_time
from app.models import ResearchTarget
from app.schemas.portfolio import InitialPosition
from app.utils.database import BaseDao


class ResearchTargetDao:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self._targets = BaseDao(model_cls=ResearchTarget)

    async def active_targets(self) -> list[ResearchTarget]:
        return list(
            await self.session.scalars(
                self._targets.select_stmt().order_by(ResearchTarget.created_at, ResearchTarget.id)
            )
        )

    async def find(self, symbol: str) -> ResearchTarget | None:
        return await self.session.scalar(
            self._targets.select_stmt(include_deleted=True).where(ResearchTarget.symbol == symbol)
        )

    async def scope_revision(self) -> dict[str, int]:
        count, revision = (
            await self.session.execute(
                select(
                    func.count(), func.coalesce(func.sum(ResearchTarget.revision), 0)
                ).select_from(ResearchTarget)
            )
        ).one()
        return {"count": int(count), "revision": int(revision)}

    async def seed_initial_holdings(
        self, positions: list[InitialPosition], created_at: str
    ) -> None:
        existing = await self.session.scalar(
            self._targets.select_stmt(ResearchTarget.id, include_deleted=True).limit(1)
        )
        if existing is not None:
            return
        rows = [
            self._targets.create(
                symbol=position.symbol,
                name=position.name,
                revision=1,
                created_at=database_time(created_at),
            )
            for position in positions
        ]
        await self._targets.insert_instances(items=rows, session=self.session)

    async def insert(self, symbol: str, name: str, created_at: str) -> ResearchTarget:
        row = self._targets.create(
            symbol=symbol,
            name=name,
            revision=1,
            created_at=database_time(created_at),
        )
        await self._targets.insert(row, session=self.session)
        return row

    async def restore_target(self, row: ResearchTarget, name: str) -> None:
        await self._targets.update(
            row,
            name=name,
            deleted_at=None,
            revision=row.revision + 1,
            session=self.session,
        )

    async def deactivate_target(self, row: ResearchTarget, removed_at: datetime) -> None:
        await self._targets.update(
            row,
            deleted_at=removed_at,
            revision=row.revision + 1,
            session=self.session,
        )
