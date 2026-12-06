"""基于本地日线的趋势外推；与当前趋势分类和交易动作分开。"""

from typing import Literal

from .portfolio import StrictModel


class ForecastMethod(StrictModel):
    name: str
    version: str


class HorizonForecast(StrictModel):
    """单个未来周期的趋势外推与历史误差诊断。"""

    horizon_days: Literal[5, 10, 20]
    direction: Literal["up", "down", "flat"]
    projected_return_pct: float
    reference_low_pct: float | None
    reference_high_pct: float | None
    calibration_count: int
    validation_count: int
    mae_pct: float | None
    baseline_mae_pct: float | None
    improves_baseline: bool | None


class TrendForecast(StrictModel):
    """预测结果、资料来源和质量闸门。"""

    symbol: str
    status: Literal["ready", "blocked"]
    method_version: str
    fit_window: int
    generated_at: str
    data_as_of: str | None
    source: str | None
    fetched_at: str | None
    adjustment: Literal["qfq"] = "qfq"
    bar_count: int
    source_revision: str
    strategy_profile_hash: str
    horizons: list[HorizonForecast]
    warnings: list[str]
    limitations: list[str]
