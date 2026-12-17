"""策略目录与追加修订，使用调用方的同一事务。"""

from typing import Any
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ResearchStrategy, StrategyRevision
from app.utils.database import BaseDao


class StrategyDao:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self._heads = BaseDao(model_cls=ResearchStrategy)

    async def summaries(self) -> list[dict[str, Any]]:
        query = (
            select(
                ResearchStrategy.key.label("id"),
                ResearchStrategy.revision,
                ResearchStrategy.generation,
                ResearchStrategy.archived,
                StrategyRevision.name,
                StrategyRevision.description,
                StrategyRevision.symbols,
            )
            .join(
                StrategyRevision,
                and_(
                    StrategyRevision.strategy_id == ResearchStrategy.id,
                    StrategyRevision.revision == ResearchStrategy.revision,
                ),
            )
            .order_by(ResearchStrategy.created_at, ResearchStrategy.id)
        )
        return [dict(row) for row in (await self.session.execute(query)).mappings()]

    async def head(self, key: str) -> ResearchStrategy | None:
        return await self.session.scalar(
            select(ResearchStrategy).where(ResearchStrategy.key == key)
        )

    async def revision(self, strategy_id: UUID, revision: int) -> StrategyRevision | None:
        return await self.session.scalar(
            select(StrategyRevision).where(
                StrategyRevision.strategy_id == strategy_id,
                StrategyRevision.revision == revision,
            )
        )

    def append(self, strategy_id: UUID, revision: int, fields: dict[str, Any]) -> None:
        self.session.add(
            StrategyRevision.create(strategy_id=strategy_id, revision=revision, **fields)
        )

    async def insert(self, key: str, fields: dict[str, Any]) -> None:
        head = ResearchStrategy.create(key=key, revision=1, generation=1, archived=False)
        self.session.add(head)
        self.append(head.id, 1, fields)
        await self.session.flush()

    async def update(self, head: ResearchStrategy, changes: dict[str, int | bool]) -> None:
        await self._heads.update(head, **changes, session=self.session)
        await self.session.flush()
