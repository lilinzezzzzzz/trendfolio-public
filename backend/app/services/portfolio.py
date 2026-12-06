"""追加式已执行账本与账户业务；金额使用整数分和 Decimal。"""

import hashlib
import json
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends

from app.clock import database_time, now_iso, timestamp
from app.config import SHANGHAI
from app.dao.market import MarketDao
from app.dao.portfolio import PortfolioDao
from app.dao.research_targets import ResearchTargetDao
from app.domain.money import fen
from app.errors import DomainError
from app.models import LedgerEntry
from app.resources import MarketDaoDep, PortfolioDaoDep, ResearchTargetDaoDep
from app.schemas import BaselineInput, EntryInput, PreferencesInput
from app.schemas.portfolio import HoldingsSnapshotInput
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

    @staticmethod
    def _apply(state: dict[str, Any], entry: LedgerEntry) -> None:
        kind = entry.kind
        if kind in {"deposit", "withdrawal"}:
            delta = entry.amount_fen * (1 if kind == "deposit" else -1)
            state["cash_fen"] += delta
            state["net_contributions_since_baseline_fen"] += delta
        elif kind == "dividend":
            state["cash_fen"] += entry.amount_fen
            state["dividends_since_baseline_fen"] += entry.amount_fen
        elif kind == "fee":
            state["cash_fen"] -= entry.amount_fen
            state["standalone_fees_fen"] += entry.amount_fen
        else:
            position = state["positions"].get(entry.symbol)
            if position is None:
                raise DomainError("首版仅支持初始化持仓中的证券；新增证券管理列入下一迭代")
            gross = fen(Decimal(entry.unit_price) * entry.quantity)
            if gross <= 0:
                raise DomainError("成交金额过小")
            if kind == "buy":
                state["cash_fen"] -= gross + entry.fees_fen
                position["quantity"] += entry.quantity
                position["total_cost_fen"] += gross + entry.fees_fen
            else:
                if entry.quantity > position["quantity"]:
                    raise DomainError("卖出份额超过账面持有份额")
                if entry.fees_fen > gross:
                    raise DomainError("交易费用不能超过卖出金额")
                removed_cost = int(
                    (
                        Decimal(position["total_cost_fen"]) * entry.quantity / position["quantity"]
                    ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                )
                state["cash_fen"] += gross - entry.fees_fen
                state["realized_pnl_since_baseline_fen"] += gross - entry.fees_fen - removed_cost
                position["quantity"] -= entry.quantity
                position["total_cost_fen"] -= removed_cost
        if state["cash_fen"] < 0:
            raise DomainError("现金不足：请先录入实际已到账资金，不能透支或把未来投入当现金")

    async def replay(self, extra: LedgerEntry | None = None) -> dict[str, Any]:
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
            "holdings_snapshot": snapshot,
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
            self._apply(state, entry)
        return state

    async def account_identity(self) -> dict[str, Any]:
        """读取归档复核所需的账户事实，复用调用方事务，不读取行情或研究档案。"""
        await begin_read_transaction(self._dao.session)
        baseline = await self.get_baseline()
        state = await self.replay() if baseline else None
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

    async def add_entry(self, data: EntryInput) -> tuple[LedgerEntry, bool]:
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
                return original, False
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
            (await self.replay(extra=entry))  # 按历史顺序重放后，所有记录仍须满足账本约束。
            await self._dao.insert_entry(entry)
            return entry, True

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
        state = await self.replay()
        current_basis = await self.get_current_basis()
        if current_basis is None:
            raise DomainError("账户尚未初始化")
        snapshot = state["holdings_snapshot"]
        positions, securities_fen = [], 0
        warnings = ["这是本地记录，不是券商实时账户；截图参考价不等于实时行情。"]
        for symbol, position in state["positions"].items():
            quote = await self._market_dao.latest_quote(symbol, as_of)
            use_quote = (
                quote is not None and quote.trade_date >= current_basis.as_of_date.isoformat()
            )
            price = Decimal(quote.close) if use_quote else position["reference_price"]
            value = fen(price * position["quantity"])
            securities_fen += value
            positions.append(
                {
                    **{k: v for k, v in position.items() if k != "reference_price"},
                    "average_cost": (
                        str(Decimal(position["total_cost_fen"]) / 100 / position["quantity"])
                        if position["quantity"]
                        else "0"
                    ),
                    "reference_price": str(price),
                    "market_value_fen": value,
                    "unrealized_pnl_fen": value - position["total_cost_fen"],
                    "price_source": quote.source if use_quote else current_basis.source,
                    "price_date": quote.trade_date if use_quote else None,
                    "price_kind": "daily_close" if use_quote else "snapshot_reference",
                }
            )
        assets = securities_fen + state["cash_fen"]
        initial_assets = baseline.cash_fen + sum(
            fen(p.reference_price * p.quantity) for p in baseline.positions
        )
        initial_cost = sum(p.total_cost_fen for p in baseline.positions)
        for p in positions:
            p["weight_of_assets_pct"] = (
                round(p["market_value_fen"] / assets * 100, 4) if assets else 0
            )
        if any(p["price_kind"] == "snapshot_reference" for p in positions):
            warnings.append("部分估值仍使用用户截图参考价，尚未导入不早于持仓基准的未复权收盘价。")
        dates = {p["price_date"] for p in positions if p["quantity"]}
        if len(dates) > 1:
            warnings.append("不同证券估值时点不一致；本页合计仅为混合时点估算。")
        result = {
            "initialized": True,
            "baseline_date": baseline.as_of_date.isoformat(),
            "baseline_source": baseline.source,
            "positions": positions,
            "cash_fen": state["cash_fen"],
            "securities_value_fen": securities_fen,
            "total_assets_fen": assets,
            "initial_assets_fen": initial_assets,
            "position_pct": round(securities_fen / assets * 100, 4) if assets else 0,
            "unrealized_pnl_fen": sum(p["unrealized_pnl_fen"] for p in positions),
            "initial_unrealized_pnl_fen": initial_assets - baseline.cash_fen - initial_cost,
            "realized_pnl_since_baseline_fen": state["realized_pnl_since_baseline_fen"],
            "net_contributions_since_baseline_fen": state["net_contributions_since_baseline_fen"],
            "estimated_investment_change_since_baseline_fen": assets
            - initial_assets
            - state["net_contributions_since_baseline_fen"],
            "warnings": warnings,
            "generated_at": now_iso(),
            "performance_note": (
                "基准后投资变动=估算资产-基准资产-基准后净入金；不是已核验的全历史收益。"
            ),
        }
        if snapshot:
            data = HoldingsSnapshotInput.model_validate(snapshot.payload)
            observed_assets = data.cash_fen + sum(
                fen(p.reference_price * p.quantity) for p in data.positions
            )
            difference = (
                data.reported_total_assets_fen - observed_assets
                if data.reported_total_assets_fen is not None
                else None
            )
            result.update(
                holdings_snapshot_id=str(snapshot.id),
                holdings_as_of_date=data.as_of_date.isoformat(),
                holdings_source=data.source,
                holdings_confirmed_at=timestamp(snapshot.confirmed_at),
                holdings_evidence=[item.model_dump() for item in data.evidence],
                reported_total_assets_fen=data.reported_total_assets_fen,
                reported_assets_difference_fen=difference,
                broker_performance=(
                    data.broker_performance.model_dump(mode="json")
                    if data.broker_performance
                    else None
                ),
                realized_pnl_since_baseline_fen=None,
                net_contributions_since_baseline_fen=None,
                estimated_investment_change_since_baseline_fen=None,
                performance_note=(
                    "当前账户以用户明确确认的最新持仓快照及之后的真实记录为准。"
                    "历史成交与资金流水不完整，基准后净入金、已实现盈亏和投资变动不计算。"
                    "券商全部盈亏按原截图单独保存，不能由当前持仓浮盈亏反推。"
                ),
            )
            warnings.append("已采用最新确认持仓；份额和成本的推算标记保留，历史账本未被改写。")
            if difference:
                warnings.append(
                    f"券商截图总资产与市值加可用资金相差{Decimal(difference) / 100:.2f}元；"
                    "差额未计为现金或收益。"
                )
        return result

    async def ledger(self) -> list[dict[str, Any]]:
        return [self.entry_dict(row) for row in await self._dao.entries(newest_first=True)]

    async def preferences(self) -> dict[str, Any]:
        payload = await self._dao.preferences()
        return payload if payload is not None else PreferencesInput().model_dump(mode="json")

    async def save_preferences(self, payload: PreferencesInput) -> dict[str, Any]:
        async with write_transaction(self._dao.session):
            await self._dao.save_preferences(payload, now_iso())
        return payload.model_dump(mode="json")

    async def recent_entries(self, limit: int) -> list[LedgerEntry]:
        return await self._dao.recent_entries(limit)


def new_portfolio_service(
    dao: PortfolioDaoDep,
    market_dao: MarketDaoDep,
    target_dao: ResearchTargetDaoDep,
) -> PortfolioService:
    return PortfolioService(dao=dao, market_dao=market_dao, target_dao=target_dao)


PortfolioServiceDep = Annotated[PortfolioService, Depends(new_portfolio_service)]
