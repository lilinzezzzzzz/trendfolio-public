"""趋势图表与 Agent 共享的只读日线研究契约。"""

from typing import Literal

from app.research_settings import StrategySettings

from .forecast import ForecastMethod
from .portfolio import StrictModel


class IndicatorPoint(StrictModel):
    trade_date: str
    ma5: float | None
    ma10: float | None
    ma20: float | None
    ma30: float | None
    ma60: float | None
    strategy_fast_ma: float | None
    strategy_slow_ma: float | None
    volume_mean20_prior: float | None


class ResearchBar(IndicatorPoint):
    adjustment: Literal["qfq"]
    open: str
    high: str
    low: str
    close: str
    volume: str
    source: str
    fetched_at: str


class KeyLevel(StrictModel):
    window: int
    sample_count: int
    high: float | None
    high_date: str | None
    low: float | None
    low_date: str | None
    distance_high_pct: float | None
    distance_low_pct: float | None


class IndicatorContract(StrictModel):
    version: Literal["daily-indicators-0.4.0"] = "daily-indicators-0.4.0"
    adjustment: Literal["qfq"] = "qfq"
    session_basis: Literal["completed_daily"] = "completed_daily"
    strategy_ma_windows: tuple[int, int]
    ma_windows: tuple[int, ...] = (5, 10, 20, 30, 60)
    level_windows: tuple[int, ...] = (20, 60)
    level_basis: str = "最近N个已收盘交易日的最高价/最低价，含最新一天；同价取最近日期"
    volume_reference: str = "当天日成交量 / 此前20个已收盘交易日均量；分母不含当天"
    volume_unit: str = "原数据源单位；跨来源不可直接比较"
    warmup: str = "窗口不满返回null；此前20日均量需要至少21条日线；零均量不计算倍数"
    price_decimals: int = 6


class CollectionStatus(StrictModel):
    status: Literal["success", "failed", "unrecorded"]
    attempted_at: str | None
    detail: str | None


class MarketDataStatus(StrictModel):
    status: Literal["ready", "no_data", "collection_failed", "needs_verification"]
    label: str
    adjustment: Literal["qfq"] = "qfq"
    session_basis: Literal["completed_daily"] = "completed_daily"
    data_as_of: str | None
    expected_session: str | None
    source: str | None
    fetched_at: str | None
    cached_after_failure: bool
    excluded_bar_count: int
    collection: CollectionStatus
    warnings: list[str]


class TrendAnalysis(StrictModel):
    symbol: str
    strategy_version: str
    generated_at: str
    data_as_of: str | None
    expected_session: str | None
    bar_count: int
    source: str | None
    state: str
    state_label: str
    previous_state: str
    short_trend: str
    medium_trend: str
    confirmed: bool
    confirmation_closes: int
    strategy_profile_hash: str
    strategy_parameters: StrategySettings
    is_current_verified: bool
    action: str
    action_label: str
    metrics: dict[str, float | str | None]
    evidence: list[str]
    quality_warnings: list[str]
    invalidation: str
    limitations: list[str]
    indicator_contract: IndicatorContract
    key_levels: list[KeyLevel]
    market_status: MarketDataStatus


class ResearchSnapshot(StrictModel):
    revision: str
    trend: TrendAnalysis
    bars: list[ResearchBar]
    forecast_method: ForecastMethod
    agent_target_research_enabled: bool = False
