"""账户写入提交后再刷新研究上下文，刷新失败保留写入回执。"""

from typing import Any

from anyio import to_thread

from app.infrastructure.holdings_evidence import verify_evidence
from app.schemas.portfolio import EntryInput, EntryResult, HoldingsSnapshotInput, PreferencesInput
from app.services.portfolio import PortfolioService
from app.services.workflow import WorkflowService


class AccountUpdates:
    def __init__(self, portfolio: PortfolioService, workflow: WorkflowService) -> None:
        self._portfolio = portfolio
        self._workflow = workflow

    async def record(self, data: EntryInput) -> EntryResult:
        entry, created = await self._portfolio.add_entry(data)
        return EntryResult(
            created=created,
            entry=entry,
            context_warning=await self._workflow.refresh_after_write(),
        )

    async def confirm(self, data: HoldingsSnapshotInput) -> dict[str, Any]:
        await to_thread.run_sync(verify_evidence, data)
        snapshot_id, created = await self._portfolio.accept_holdings_snapshot(data)
        return {
            "snapshot_id": str(snapshot_id),
            "created": created,
            "context_warning": await self._workflow.refresh_after_write(),
        }

    async def save_preferences(self, data: PreferencesInput) -> dict[str, Any]:
        result = await self._portfolio.save_preferences(data)
        await self._workflow.refresh_after_write()
        return result
