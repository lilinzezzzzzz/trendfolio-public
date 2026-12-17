"""按原始金额和份额重放账本，以未复权收盘价或确认参考价估值。"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.domain.money import fen
from app.errors import DomainError
from app.schemas.portfolio import BaselineInput, HoldingsSnapshotInput


@dataclass(frozen=True)
class LedgerMovement:
    kind: str
    symbol: str | None
    quantity: int
    unit_price: str
    fees_fen: int
    amount_fen: int


@dataclass(frozen=True)
class ClosingQuote:
    trade_date: str
    close: str
    source: str


@dataclass(frozen=True)
class ConfirmedHoldings:
    id: str
    confirmed_at: str
    data: HoldingsSnapshotInput


def apply_entry(state: dict[str, Any], entry: LedgerMovement) -> None:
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


def value_portfolio(
    state: dict[str, Any],
    baseline: BaselineInput,
    current_basis: BaselineInput,
    quotes: dict[str, ClosingQuote],
    generated_at: str,
) -> dict[str, Any]:
    snapshot: ConfirmedHoldings | None = state["holdings_snapshot"]
    positions, securities_fen = [], 0
    warnings = ["这是本地记录，不是券商实时账户；截图参考价不等于实时行情。"]
    for symbol, position in state["positions"].items():
        quote = quotes.get(symbol)
        if quote is not None and quote.trade_date < current_basis.as_of_date.isoformat():
            quote = None
        price = Decimal(quote.close) if quote is not None else position["reference_price"]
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
                "price_source": quote.source if quote is not None else current_basis.source,
                "price_date": quote.trade_date if quote is not None else None,
                "price_kind": "daily_close" if quote is not None else "snapshot_reference",
            }
        )
    assets = securities_fen + state["cash_fen"]
    initial_assets = baseline.cash_fen + sum(
        fen(p.reference_price * p.quantity) for p in baseline.positions
    )
    initial_cost = sum(p.total_cost_fen for p in baseline.positions)
    for p in positions:
        p["weight_of_assets_pct"] = round(p["market_value_fen"] / assets * 100, 4) if assets else 0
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
        "generated_at": generated_at,
        "performance_note": (
            "基准后投资变动=估算资产-基准资产-基准后净入金；不是已核验的全历史收益。"
        ),
    }
    if snapshot:
        data = snapshot.data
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
            holdings_confirmed_at=snapshot.confirmed_at,
            holdings_evidence=[item.model_dump() for item in data.evidence],
            reported_total_assets_fen=data.reported_total_assets_fen,
            reported_assets_difference_fen=difference,
            broker_performance=(
                data.broker_performance.model_dump(mode="json") if data.broker_performance else None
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
