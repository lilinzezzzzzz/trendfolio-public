"""换手率附件的可公开字段。时间均带时区，波段输入另按北京时间校验。"""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class ShareObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    symbol: str = Field(pattern=r"^[15][0-9]{5}$")
    stat_date: str
    source: Literal["SSE", "SZSE"]
    name: str | None = Field(default=None, max_length=120)
    etf_type: str | None = Field(default=None, max_length=32)
    sequence: str | None = Field(default=None, max_length=12)
    raw_value: str
    raw_unit: Literal["份", "万份"]
    shares: int = Field(gt=0, le=2**53 - 1)
    disclosed_at: AwareDatetime | None = None
    fetched_at: AwareDatetime


class ShareHistory(BaseModel):
    observations: dict[str, list[ShareObservation]]
    not_disclosed: list[str] = []
    gaps: dict[str, str]


class TurnoverSample(BaseModel):
    volume_shares: float | None = None
    turnover_pct: float | None = None
    denominator: ShareObservation | None = None
    lag_sessions: int | None = None
    reason: str | None = None
    missing: list[str] = []


class TurnoverPeriod(BaseModel):
    status: str
    sessions: list[str]
    valid_count: int
    calendar_shortfall: int
    gaps: dict[str, str]
    reason: str | None
    median_turnover_pct: float | None
    relative_turnover: float | None
    percentile_pct: float | None


class TurnoverWindow(BaseModel):
    status: str
    start_minute: str | None = None
    end_minute: str | None = None
    current: TurnoverSample | None = None
    samples: dict[str, TurnoverSample] = {}
    periods: dict[str, TurnoverPeriod] = {}
    reason: str | None = None
    available_minutes: int | None = None


class SwingSegment(TurnoverSample):
    start_minute: str
    end_minute: str
    minute_count: int


class SwingTurnover(BaseModel):
    status: str
    start: str
    confirmed_at: str
    end: str
    trading_days: int
    segments: dict[str, SwingSegment]
    turnover_pct: float | None
    change_pct: float | None
    start_open: float | None
    end_close: float | None
    gaps: dict[str, str]


class TurnoverSeries(BaseModel):
    windows: dict[str, TurnoverWindow]
    swing: SwingTurnover | None = None


class TurnoverReport(BaseModel):
    fund_shares: ShareHistory
    as_of: TurnoverSeries
    retrospective: TurnoverSeries
