from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import StrictModel


class InitialPosition(StrictModel):
    symbol: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=50)
    quantity: int = Field(gt=0, le=100_000_000)
    total_cost_fen: int = Field(ge=0)
    reference_price: Decimal = Field(gt=0, max_digits=16, decimal_places=8)
    cost_is_inferred: bool = True
    quantity_is_inferred: bool = False


class BaselineInput(StrictModel):
    as_of_date: date
    source: str = Field(min_length=1, max_length=200)
    cash_fen: int = Field(ge=0)
    positions: list[InitialPosition] = Field(min_length=1, max_length=50)
    note: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def check_symbols(self):
        if len({p.symbol for p in self.positions}) != len(self.positions):
            raise ValueError("初始化持仓代码不能重复")
        return self


class ScreenshotEvidence(StrictModel):
    path: str = Field(min_length=1, max_length=500, pattern=r"^private/")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class BrokerPerformance(StrictModel):
    total_pnl_fen: int
    return_pct: Decimal = Field(max_digits=16, decimal_places=6)
    period_label: str = Field(min_length=1, max_length=100)
    source: str = Field(min_length=1, max_length=200)
    submitted_on: date
    market_date: date | None = None


class HoldingsSnapshotInput(BaselineInput):
    request_id: str = Field(min_length=8, max_length=64, pattern=r"^[\w-]+$")
    expected_account_version: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence: list[ScreenshotEvidence] = Field(min_length=1, max_length=10)
    reported_total_assets_fen: int | None = Field(default=None, ge=0)
    broker_performance: BrokerPerformance | None = None


class EntryInput(StrictModel):
    request_id: str = Field(min_length=8, max_length=64, pattern=r"^[\w-]+$")
    occurred_at: datetime
    kind: Literal["buy", "sell", "deposit", "withdrawal", "dividend", "fee"]
    symbol: str | None = Field(default=None, pattern=r"^\d{6}$")
    quantity: int = Field(default=0, ge=0, le=100_000_000)
    unit_price: Decimal = Field(default=Decimal("0"), ge=0, max_digits=16, decimal_places=8)
    fees_fen: int = Field(default=0, ge=0)
    amount_fen: int = Field(default=0, ge=0)
    note: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def validate_kind(self):
        if self.occurred_at.tzinfo is None:
            raise ValueError("成交/入出金时间必须带时区，例如 +08:00")
        if self.kind in {"buy", "sell"}:
            if not self.symbol or self.quantity <= 0 or self.unit_price <= 0:
                raise ValueError("买卖记录须包含代码、正份额和成交价格")
            if self.amount_fen:
                raise ValueError("买卖金额由份额和价格计算，不要另填金额")
        else:
            if self.amount_fen <= 0 or self.quantity or self.unit_price or self.fees_fen:
                raise ValueError("资金记录只填写正金额，不填写份额、价格和交易费用")
            if self.kind in {"deposit", "withdrawal", "fee"} and self.symbol:
                raise ValueError("该资金类型不应带证券代码")
        return self


class PreferencesInput(StrictModel):
    horizon_months: int = Field(default=6, ge=6, le=240)
    monthly_min_fen: int = Field(default=0, ge=0)
    monthly_max_fen: int = Field(
        default_factory=lambda data: data["monthly_min_fen"],
        ge=0,
        description="请求省略时取每月新增资金下限。",
    )
    max_drawdown_pct: Decimal | None = Field(default=None, gt=0, le=100)
    allow_intraday_trading: Literal[False] = False
    rising_market_policy: Literal["hold_or_reduce"] = "hold_or_reduce"

    @model_validator(mode="after")
    def check_range(self):
        if self.monthly_max_fen < self.monthly_min_fen:
            raise ValueError("新增资金上限不能小于下限")
        return self


class PositionOutput(BaseModel):
    symbol: str
    name: str
    quantity: int
    total_cost_fen: int
    average_cost: str
    reference_price: str
    market_value_fen: int
    unrealized_pnl_fen: int
    weight_of_assets_pct: float
    price_source: str
    price_date: str | None
    price_kind: Literal["daily_close", "snapshot_reference"]
    cost_is_inferred: bool
    quantity_is_inferred: bool = False


class PortfolioOutput(BaseModel):
    initialized: bool
    positions: list[PositionOutput]
    warnings: list[str]
    baseline_date: str | None = None
    baseline_source: str | None = None
    total_assets_fen: int | None = None
    cash_fen: int | None = None
    securities_value_fen: int | None = None
    position_pct: float | None = None
    unrealized_pnl_fen: int | None = None
    initial_assets_fen: int | None = None
    initial_unrealized_pnl_fen: int | None = None
    realized_pnl_since_baseline_fen: int | None = None
    net_contributions_since_baseline_fen: int | None = None
    estimated_investment_change_since_baseline_fen: int | None = None
    performance_note: str | None = None
    generated_at: str | None = None
    holdings_snapshot_id: UUID | None = None
    holdings_as_of_date: str | None = None
    holdings_source: str | None = None
    holdings_confirmed_at: str | None = None
    holdings_evidence: list[ScreenshotEvidence] | None = None
    reported_total_assets_fen: int | None = None
    reported_assets_difference_fen: int | None = None
    broker_performance: BrokerPerformance | None = None


class LedgerOutput(BaseModel):
    id: UUID
    sequence: int
    request_id: str
    occurred_at: str
    kind: Literal["buy", "sell", "deposit", "withdrawal", "dividend", "fee"]
    symbol: str | None
    quantity: int
    unit_price: str
    fees_fen: int
    amount_fen: int
    note: str
    created_at: str


class EntryResult(BaseModel):
    created: bool
    entry: LedgerOutput
    context_warning: str | None
