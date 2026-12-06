"""60日对数趋势外推及按时间向前滚动的历史误差诊断，不读取账户或外部服务。"""

import math
from collections.abc import Sequence
from statistics import mean, median
from typing import Literal

from app.schemas.forecast import HorizonForecast

METHOD_NAME = "60 日对数趋势外推"
METHOD_VERSION = "log-trend-0.1.0"
FIT_WINDOW = 60
HORIZONS: tuple[Literal[5, 10, 20], ...] = (5, 10, 20)
MIN_CALIBRATION = 12
MIN_VALIDATION = 5
ERROR_WINDOW = 60


def project_log_price(log_prices: Sequence[float], origin: int, horizon: int) -> float:
    """仅拟合截至 origin 的60个收盘值；origin 之后的值不参与回归。"""
    sample = log_prices[origin + 1 - FIT_WINDOW : origin + 1]
    if len(sample) != FIT_WINDOW:
        raise ValueError("趋势外推需要至少60个已收盘交易日")
    center = (FIT_WINDOW - 1) / 2
    average = mean(sample)
    numerator = sum((index - center) * (value - average) for index, value in enumerate(sample))
    denominator = sum((index - center) ** 2 for index in range(FIT_WINDOW))
    slope = numerator / denominator
    return average + slope * (FIT_WINDOW - 1 + horizon - center)


def quantile(values: Sequence[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def horizon_forecast(
    log_prices: Sequence[float],
    horizon: Literal[5, 10, 20],
) -> HorizonForecast:
    errors: list[float] = []
    model_errors: list[float] = []
    baseline_errors: list[float] = []
    # 相邻起点相距 horizon；只有完整走完预测周期的标签才可加入误差样本。
    for origin in range(FIT_WINDOW - 1, len(log_prices) - horizon, horizon):
        projected = project_log_price(log_prices, origin, horizon)
        if len(errors) >= MIN_CALIBRATION:
            corrected = projected + median(errors[-ERROR_WINDOW:])
            predicted_return = math.expm1(corrected - log_prices[origin]) * 100
            actual_return = math.expm1(log_prices[origin + horizon] - log_prices[origin]) * 100
            model_errors.append(abs(predicted_return - actual_return))
            baseline_errors.append(abs(actual_return))
        # 必须在本次预测完成后才纳入其误差，防止用验证标签校正自身。
        errors.append(log_prices[origin + horizon] - projected)

    calibration = errors[-ERROR_WINDOW:]
    enough_calibration = len(calibration) >= MIN_CALIBRATION
    projected = project_log_price(log_prices, len(log_prices) - 1, horizon)
    current = log_prices[-1]
    correction = median(calibration) if enough_calibration else 0.0
    projected_return = round(math.expm1(projected + correction - current) * 100, 2)
    low = high = None
    if enough_calibration:
        low = round(math.expm1(projected + quantile(calibration, 0.1) - current) * 100, 2)
        high = round(math.expm1(projected + quantile(calibration, 0.9) - current) * 100, 2)
    count = min(len(model_errors), ERROR_WINDOW)
    mae = baseline_mae = None
    improves = None
    if count >= MIN_VALIDATION:
        mae = round(mean(model_errors[-ERROR_WINDOW:]), 2)
        baseline_mae = round(mean(baseline_errors[-ERROR_WINDOW:]), 2)
        improves = mae < baseline_mae
    return HorizonForecast(
        horizon_days=horizon,
        direction="up" if projected_return > 0 else "down" if projected_return < 0 else "flat",
        projected_return_pct=projected_return,
        reference_low_pct=low,
        reference_high_pct=high,
        calibration_count=len(calibration),
        validation_count=count,
        mae_pct=mae,
        baseline_mae_pct=baseline_mae,
        improves_baseline=improves,
    )


def calculate_forecasts(prices: Sequence[float]) -> list[HorizonForecast]:
    if len(prices) < FIT_WINDOW:
        raise ValueError("趋势外推需要至少60个已收盘交易日")
    if any(not math.isfinite(value) or value <= 0 for value in prices):
        raise ValueError("价格必须为有限正数，当前日线无法用于趋势外推")
    log_prices = [math.log(value) for value in prices]
    try:
        return [horizon_forecast(log_prices, horizon) for horizon in HORIZONS]
    except OverflowError as exc:
        raise ValueError("价格变化过大，无法稳定计算趋势外推") from exc
