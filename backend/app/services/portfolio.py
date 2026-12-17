"""追加式已执行账本与账户业务；金额使用整数分和 Decimal。"""

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.clock import database_time, now_iso, timestamp
from app.config import SHANGHAI
from app.dao.market import MarketDao
from app.dao.portfolio import PortfolioDao
from app.dao.research_targets import ResearchTargetDao
from app.domain.portfolio import ConfirmedHoldings, LedgerMovement, apply_entry, value_portfolio
from app.errors import DomainError
from app.models import LedgerEntry
from app.schemas.portfolio import (
    BaselineInput,
    EntryInput,
    HoldingsSnapshotInput,
    LedgerOutput,
    PreferencesInput,
)
from app.utils.database import begin_read_transaction, write_transaction


class PortfolioService:
    def __init__(
        self,
        dao: PortfolioDao,
        market_dao: MarketDao,
        target_dao: ResearchTargetDao,
    ) -> None:
        self._dao = dao
        self._market_dao = market_dao
        self._target_dao = target_dao

    async def get_baseline(self) -> BaselineInput | None:
        return await self._dao.get_baseline()

    async def get_current_basis(self) -> BaselineInput | None:
        snapshot = await self._dao.latest_holdings_snapshot()
        if snapshot:
            return HoldingsSnapshotInput.model_validate(snapshot.payload)
        return await self.get_baseline()

    async def account_version(self) -> str:
        identity = await self.account_identity()
        return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()

    async def accept_holdings_snapshot(self, data: HoldingsSnapshotInput) -> tuple[UUID, bool]:
        async with write_transaction(self._dao.session):
            original = await self._dao.snapshot_by_request(data.request_id)
            if original:
                if HoldingsSnapshotInput.model_validate(original.payload) != data:
                    raise DomainError("同一请求ID不能对应不同持仓快照")
                return original.id, False
            basis = await self.get_current_basis()
            if not basis:
                raise DomainError("请先建立初始持仓基准")
            if not basis.as_of_date <= data.as_of_date <= datetime.now(SHANGHAI).date():
                raise DomainError("持仓确认日期不能早于当前持仓依据或晚于今天")
            entries = await self._dao.entries()
            if any(
                e.occurred_at.replace(tzinfo=UTC).astimezone(SHANGHAI).date() > data.as_of_date
                for e in entries
            ):
                raise DomainError("快照日期早于已有实际记录，不能覆盖后续持仓")
            if await self.account_version() != data.expected_account_version:
                raise DomainError("账户已变化，请重新核对后确认持仓快照")
            row = await self._dao.insert_holdings_snapshot(
                data, datetime.now(SHANGHAI).isoformat(timespec="microseconds")
            )
            return row.id, True

    async def initialize(self, baseline: BaselineInput) -> None:
        async with write_transaction(self._dao.session):
            if baseline.as_of_date > datetime.now(SHANGHAI).date():
                raise DomainError("基准日期不能在未来")
            if await self._dao.has_baseline():
                raise DomainError("账户已经初始化；禁止用新快照静默覆盖原账本")
            await self._dao.insert_baseline(baseline, now_iso())
            await self._target_dao.seed_initial_holdings(baseline.positions, now_iso())

    async def initialize_and_overview(self, baseline: BaselineInput) -> dict[str, Any]:
        await self.initialize(baseline)
        return await self.overview()

    async def _replay(self, extra: LedgerEntry | None = None) -> dict[str, Any]:
        baseline = await self.get_current_basis()
        if not baseline:
            raise DomainError("账户尚未初始化")
        snapshot = await self._dao.latest_holdings_snapshot()
        state = {
            "cash_fen": baseline.cash_fen,
            "net_contributions_since_baseline_fen": 0,
            "realized_pnl_since_baseline_fen": 0,
            "dividends_since_baseline_fen": 0,
            "standalone_fees_fen": 0,
            "positions": {p.symbol: p.model_dump() for p in baseline.positions},
            "holdings_snapshot": ConfirmedHoldings(
                str(snapshot.id),
                timestamp(snapshot.confirmed_at),
                HoldingsSnapshotInput.model_validate(snapshot.payload),
            )
            if snapshot
            else None,
        }
        entries = await self._dao.entries()
        if snapshot:
            entries = [e for e in entries if e.sequence > snapshot.covered_ledger_sequence]
        if extra:
            entries.append(extra)
            entries.sort(key=lambda e: e.occurred_at)
        for entry in entries:
            if snapshot and entry.occurred_at <= snapshot.confirmed_at:
                raise DomainError("记录发生在最新持仓确认之前；历史流水须另行对账，避免重复计入")
            apply_entry(
                state,
                LedgerMovement(
                    kind=entry.kind,
                    symbol=entry.symbol,
                    quantity=entry.quantity,
                    unit_price=entry.unit_price,
                    fees_fen=entry.fees_fen,
                    amount_fen=entry.amount_fen,
                ),
            )
        return state

    async def account_identity(self) -> dict[str, Any]:
        """读取归档复核所需的账户事实，复用调用方事务，不读取行情或研究档案。"""
        await begin_read_transaction(self._dao.session)
        baseline = await self.get_baseline()
        state = await self._replay() if baseline else None
        entries = await self._dao.recent_entries(200)
        targets = await self._target_dao.active_targets()
        return {
            "positions": [
                (position["symbol"], position["quantity"], position["total_cost_fen"])
                for position in state["positions"].values()
            ]
            if state
            else [],
            "cash_fen": state["cash_fen"] if state else None,
            "executed_ids": [str(entry.id) for entry in entries],
            "holdings_snapshot_id": (
                str(state["holdings_snapshot"].id) if state and state["holdings_snapshot"] else None
            ),
            "research_targets": [(t.symbol, t.name, t.revision) for t in targets],
        }

    async def add_entry(self, data: EntryInput) -> tuple[LedgerOutput, bool]:
        # SQLite BEGIN IMMEDIATE 将现金、持仓校验与记录写入串行化。
        async with write_transaction(self._dao.session):
            original = await self._dao.entry_by_request(data.request_id)
            values = data.model_dump(exclude={"occurred_at", "unit_price"})
            values.update(
                occurred_at=database_time(data.occurred_at),
                unit_price=format(data.unit_price, "f"),
            )
            if original:
                previous = {k: getattr(original, k) for k in values}
                # 价格文本末尾的零可能不同，但不影响数值含义。
                previous["unit_price"] = Decimal(previous["unit_price"])
                compare = dict(values, unit_price=Decimal(values["unit_price"]))
                if previous != compare:
                    raise DomainError("同一请求ID不能对应不同内容")
                return LedgerOutput.model_validate(self.entry_dict(original)), False
            baseline = await self.get_current_basis()
            if not baseline:
                raise DomainError("账户尚未初始化")
            local_time = data.occurred_at.astimezone(SHANGHAI)
            snapshot = await self._dao.latest_holdings_snapshot()
            if snapshot and database_time(local_time) <= snapshot.confirmed_at:
                raise DomainError("记录发生在最新持仓确认之前；历史流水须另行对账，避免重复计入")
            if not snapshot and local_time.date() <= baseline.as_of_date:
                raise DomainError("首版基准按当日结束计算：只录入基准日期之后实际已发生的记录")
            if local_time > datetime.now(SHANGHAI):
                raise DomainError("不能录入未来或尚未成交的交易")
            if data.symbol and data.symbol not in {p.symbol for p in baseline.positions}:
                raise DomainError("证券不在当前已确认持仓中")
            entry = await self._dao.new_entry(data, now_iso())
            (await self._replay(extra=entry))  # 按历史顺序重放后，所有记录仍须满足账本约束。
            await self._dao.insert_entry(entry)
            return LedgerOutput.model_validate(self.entry_dict(entry)), True

    @staticmethod
    def entry_dict(entry: LedgerEntry) -> dict[str, Any]:
        return {
            k: str(entry.id)
            if k == "id"
            else timestamp(getattr(entry, k))
            if k in {"created_at", "occurred_at"}
            else getattr(entry, k)
            for k in (
                "id",
                "sequence",
                "request_id",
                "occurred_at",
                "kind",
                "symbol",
                "quantity",
                "unit_price",
                "fees_fen",
                "amount_fen",
                "note",
                "created_at",
            )
        }

    async def overview(self, *, as_of: str | None = None) -> dict[str, Any]:
        baseline = await self.get_baseline()
        if not baseline:
            return {"initialized": False, "positions": [], "warnings": ["请先导入持仓基准"]}
        state = await self._replay()
        current_basis = await self.get_current_basis()
        if current_basis is None:
            raise DomainError("账户尚未初始化")
        quotes = await self._market_dao.latest_quotes(list(state["positions"]), as_of)
        return value_portfolio(state, baseline, current_basis, quotes, now_iso())

    async def ledger(self) -> list[dict[str, Any]]:
        return [self.entry_dict(row) for row in await self._dao.entries(newest_first=True)]

    async def preferences(self) -> dict[str, Any]:
        payload = await self._dao.preferences()
        return payload if payload is not None else PreferencesInput().model_dump(mode="json")

    async def save_preferences(self, payload: PreferencesInput) -> dict[str, Any]:
        async with write_transaction(self._dao.session):
            await self._dao.save_preferences(payload, now_iso())
        return payload.model_dump(mode="json")
