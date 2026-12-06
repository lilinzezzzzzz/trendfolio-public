"""当前接口响应；历史研究正文继续按其留档版本读取。"""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from .portfolio import BrokerPerformance, CalendarInput, ScreenshotEvidence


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


class BarOutput(BaseModel):
    trade_date: str
    adjustment: Literal["raw", "qfq"]
    open: str
    high: str
    low: str
    close: str
    volume: str
    source: str
    fetched_at: str


class BarHistory(BaseModel):
    symbol: str
    adjustment: Literal["raw", "qfq"]
    bars: list[BarOutput]


class MarketResult(BaseModel):
    symbol: str
    sessions: int
    last_date: str
    source: str
    mode: Literal["replace_entire_series"]


class SyncRunOutput(BaseModel):
    id: UUID
    symbol: str
    status: str
    detail: str
    created_at: str


class CalendarStatus(BaseModel):
    calendar: CalendarInput | None
    expected_session: str | None
    warning: str | None


class ReportSummary(BaseModel):
    id: UUID
    created_at: str


class LegacyHealth(BaseModel):
    status: str
    version: str
    mode: str
