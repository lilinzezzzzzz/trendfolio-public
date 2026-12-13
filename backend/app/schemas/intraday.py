"""浏览器可见的盘中指标，排除本地文件路径、连接地址与原始行情报文。"""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class IntradayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trade_date: date
    cutoff: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    refresh: bool = Field(default=False, strict=True)


class VolumeSample(BaseModel):
    volume_shares: float | None = None
    reason: str | None = None
    missing: list[str] = []


class VolumePeriod(BaseModel):
    sessions: list[str]
    valid_count: int
    calendar_shortfall: int
    gaps: dict[str, str]
    reason: str | None
    median_volume_shares: float | None
    relative_volume: float | None
    relative_volume_label: str
    percentile_pct: float | None


class VolumeWindow(BaseModel):
    status: str
    reason: str | None = None
    start_minute: str | None = None
    end_minute: str | None = None
    current: VolumeSample | None = None
    samples: dict[str, VolumeSample] = {}
    periods: dict[str, VolumePeriod] = {}


class PriceMotion(BaseModel):
    minutes: int
    start: str | None = None
    end: str | None = None
    speed: float | None = None
    previous_speed: float | None = None
    acceleration: float | None = None
    bp_per_100m_cny: float | None = None
    reason: str | None = None
    acceleration_gap: str | None = None


class VolumePhase(VolumeSample):
    start: str
    end: str
    local_ratio: float | None = None
    local_label: str | None = None
    yesterday_ratio: float | None = None
    yesterday_label: str | None = None
    yesterday_gap: str | None = None
    baseline_shares: float | None = None
    baseline_ratio: float | None = None
    level: str | None = None
    streak: int | None = None
    high_pullback: bool = False
    sequence: str | None = None


class TradeFlow(BaseModel):
    start: str
    end: str
    buy_cny: float | None = None
    sell_cny: float | None = None
    buy_ratio_pct: float | None = None
    net_amount_cny: float | None = None
    reason: str | None = None


class PriceProfile(BaseModel):
    days: int
    sessions: list[str]
    valid_count: int
    gaps: dict[str, str]
    poc_price: float | None = None
    value_area_low: float | None = None
    value_area_high: float | None = None
    value_area_coverage_pct: float | None = None


class IntradayReport(BaseModel):
    symbol: str
    trade_date: date
    cutoff: str
    generated_at: datetime
    evidence_mode: str
    request_id: str
    context_version: str
    source: str
    status: str
    windows: dict[str, VolumeWindow]
    motion: list[PriceMotion]
    phases: list[VolumePhase]
    flows: list[TradeFlow]
    profiles: list[PriceProfile]
    gaps: list[str]


class BookLevel(BaseModel):
    price: float = Field(gt=0, allow_inf_nan=False)
    lots: float = Field(ge=0, allow_inf_nan=False)


class QuotePoint(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    symbol: str
    quote_time: datetime
    fetched_at: datetime
    source: str
    price: float | None
    iopv: float | None
    premium_pct: float | None
    bid_total_lots: float | None
    ask_total_lots: float | None
    order_book_imbalance_pct: float | None
    bids: list[BookLevel] = Field(max_length=5)
    asks: list[BookLevel] = Field(max_length=5)


class IntradayArchive(BaseModel):
    symbol: str
    trade_date: date
    reports: list[IntradayReport]
    quotes: list[QuotePoint]
    gaps: list[str]
