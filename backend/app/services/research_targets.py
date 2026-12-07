"""独立维护 ETF 研究范围，不创建交易或改写持仓。"""

from typing import Annotated, Any

from fastapi import Depends

from app.clock import database_time, now_iso, timestamp
from app.dao.research_targets import ResearchTargetDao
from app.errors import DomainError
from app.models import ResearchTarget
from app.resources import ResearchTargetDaoDep
from app.schemas.research_targets import ResearchTargetInput
from app.utils.database import write_transaction


class ResearchTargetService:
    def __init__(self, dao: ResearchTargetDao) -> None:
        self._dao = dao

    @staticmethod
    def output(row: ResearchTarget) -> dict[str, Any]:
        return {
            "symbol": row.symbol,
            "name": row.name,
            "revision": row.revision,
            "created_at": timestamp(row.created_at),
            "updated_at": timestamp(row.updated_at),
        }

    async def list(self) -> list[dict[str, Any]]:
        rows = await self._dao.active_targets()
        return [self.output(row) for row in rows]

    async def contains(self, symbol: str) -> bool:
        row = await self._dao.find(symbol)
        return row is not None and row.deleted_at is None

    async def get(self, symbol: str) -> dict[str, Any] | None:
        row = await self._dao.find(symbol)
        return self.output(row) if row is not None and row.deleted_at is None else None

    async def scope_revision(self) -> dict[str, int]:
        return await self._dao.scope_revision()

    async def add(self, data: ResearchTargetInput) -> tuple[dict[str, Any], bool]:
        async with write_transaction(self._dao.session):
            row = await self._dao.find(data.symbol)
            if row and row.deleted_at is None:
                if row.name != data.name:
                    raise DomainError("该代码已在观察列表中，名称不同，请先核对")
                return self.output(row), False
            if row:
                await self._dao.restore_target(row, data.name)
            else:
                row = await self._dao.insert(data.symbol, data.name, now_iso())
            return self.output(row), True

    async def remove(self, symbol: str) -> bool:
        async with write_transaction(self._dao.session):
            row = await self._dao.find(symbol)
            if not row or row.deleted_at is not None:
                return False
            await self._dao.deactivate_target(row, database_time(now_iso()))
            return True


def new_research_target_service(dao: ResearchTargetDaoDep) -> ResearchTargetService:
    return ResearchTargetService(dao)


ResearchTargetServiceDep = Annotated[ResearchTargetService, Depends(new_research_target_service)]
