"""账户研究快照与历史报告用例。"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends

from app.clock import now_iso
from app.dao.research import ResearchDao
from app.errors import ReportNotFoundError
from app.resources import ResearchDaoDep
from app.utils.database import write_transaction

from .portfolio import PortfolioService, PortfolioServiceDep
from .research_targets import ResearchTargetService, ResearchTargetServiceDep
from .trend import TrendService, TrendServiceDep


class ReportService:
    def __init__(
        self,
        dao: ResearchDao,
        portfolio: PortfolioService,
        trend: TrendService,
        targets: ResearchTargetService,
    ) -> None:
        self._dao = dao
        self._portfolio = portfolio
        self._trend = trend
        self._targets = targets

    async def trends(self) -> list[dict[str, Any]]:
        targets = await self._targets.list()
        return [await self._trend.analyze(target["symbol"]) for target in targets]

    async def export_context(self) -> dict[str, Any]:
        return {
            "schema_version": "0.2.0",
            "generated_at": now_iso(),
            "portfolio": await self._portfolio.overview(),
            "research_targets": await self._targets.list(),
            "trends": await self.trends(),
            "ledger": await self._portfolio.ledger(),
            "privacy_notice": "包含个人持仓和交易记录；只向明确授权的对象分享。无自动ChatGPT同步。",
        }

    async def snapshot_report(self) -> dict[str, Any]:
        payload = await self.export_context()
        async with write_transaction(self._dao.session):
            row = await self._dao.insert(payload, now_iso())
            result = {"id": row.id, "created_at": row.created_at, "payload": payload}
        return result

    async def reports(self) -> list[dict[str, Any]]:
        rows = await self._dao.rows(None)
        return [{"id": row.id, "created_at": row.created_at} for row in rows]

    async def report(self, report_id: UUID) -> dict[str, Any]:
        row = await self._dao.get(report_id)
        if not row:
            raise ReportNotFoundError("报告不存在")
        payload = row.payload
        if payload.get("kind"):
            raise ReportNotFoundError("请通过研究工作流入口读取这类记录")
        return payload


def new_report_service(
    dao: ResearchDaoDep,
    portfolio: PortfolioServiceDep,
    trend: TrendServiceDep,
    targets: ResearchTargetServiceDep,
) -> ReportService:
    return ReportService(dao=dao, portfolio=portfolio, trend=trend, targets=targets)


ReportServiceDep = Annotated[ReportService, Depends(new_report_service)]
