"""策略页、并发保存、历史定义和本地生效；仅使用合成数据及隔离 TOML。"""

from dataclasses import replace

import pytest

from app.composition import create_services
from app.config import load_settings
from app.domain.strategy import describe_strategy
from app.domain.trend import classify, confirmed_trend
from tests.research_helpers import MONDAY
from tests.test_trend_and_market import synthetic_bars


@pytest.mark.parametrize("legacy_configuration", ["version", "group", "both_groups"])
def test_configuration_requires_strategy_group_and_current_version(
    configured_settings, legacy_configuration
):
    from pydantic import ValidationError

    from tests.helpers import read_config, save_config

    path = configured_settings.source_file
    raw = read_config(path)
    if legacy_configuration == "version":
        raw["research"]["version"] = 6
    elif legacy_configuration == "group":
        raw["research"]["rules"] = raw["research"].pop("strategy")
    else:
        raw["research"]["rules"] = raw["research"]["strategy"]
    save_config(path, raw)
    with pytest.raises(ValidationError):
        load_settings(path)


def test_strategy_parameters_change_features_and_keep_quality_floor(configured_settings):
    p = configured_settings.research.strategy.parameters()
    bars = synthetic_bars(1)
    normal = classify(bars, parameters=p)
    assert normal["state"] == "uptrend"
    high_threshold = replace(p, slope_threshold_pct=10.0)
    assert classify(bars, parameters=high_threshold)["short_trend"] == "mixed"
    custom = replace(p, fast_ma_window=15, slow_ma_window=45)
    assert (
        classify(bars, parameters=custom)["metrics"]["strategy_fast_ma"]
        != normal["metrics"]["strategy_fast_ma"]
    )
    assert custom.minimum_bars == 65
    longer = replace(p, slow_ma_window=100)
    assert longer.minimum_bars == 105
    assert classify(bars, parameters=longer)["state"] == "unknown"
    assert [s["state"] for s in describe_strategy(custom)] == [
        "downtrend",
        "rebound",
        "uptrend",
        "pullback",
        "weakening",
        "stabilizing",
    ]


async def test_two_and_three_close_confirmation_are_distinct(study, settings, monkeypatch):
    from unittest.mock import create_autospec

    import app.domain.trend as trend_module
    from app.dao.market import MarketDao
    from app.services.market import MarketService
    from app.services.trend import TrendService

    services = create_services(study, settings)
    bars = await services.market.bars_for("515880")
    original = classify

    def classify_with_earlier_change(rows, **kwargs):
        result = original(rows, **kwargs)
        if len(rows) == len(bars) - 2:
            result["state"] = "weakening"
        return result

    monkeypatch.setattr(trend_module, "classify", classify_with_earlier_change)
    dao = create_autospec(MarketDao, instance=True)
    dao.session = study
    dao.latest_sync_run.return_value = None
    market = create_autospec(MarketService, instance=True)
    market.bars_for.return_value = bars
    market.expected_session.return_value = (bars[-1]["trade_date"], None)
    market.calendar.return_value = await services.market.calendar()
    market.research_scope_revision.return_value = await services.targets.scope_revision()
    params = settings.research.strategy.parameters()
    first = await TrendService(dao, market, params).research_snapshot("515880", MONDAY)
    second = await TrendService(
        dao, market, replace(params, confirmation_closes=3)
    ).research_snapshot("515880", MONDAY)
    assert first["trend"]["confirmed"] is True
    assert second["trend"]["confirmed"] is False


@pytest.mark.parametrize(
    "change",
    [
        {"fast_ma_window": 60},
        {"fast_ma_window": 1},
        {"slow_ma_window": 251},
        {"slope_periods": 0},
        {"structure_window": 0},
        {"confirmation_closes": 11},
        {"slope_threshold_pct": -0.1},
        {"fast_ma_window": "15"},
        {"fast_ma_window": 15.5},
        {"unknown": True},
    ],
)
def test_daily_engine_validates_its_own_configuration(configured_settings, change):
    from pydantic import ValidationError

    from app.research_settings import StrategySettings

    with pytest.raises(ValidationError):
        StrategySettings.model_validate(
            {**configured_settings.research.strategy.model_dump(), **change}
        )


def test_confirmation_requires_enough_complete_daily_samples(configured_settings):
    params = configured_settings.research.strategy.parameters()
    bars = synthetic_bars(count=params.minimum_bars + 1)
    assert classify(bars, parameters=params)["state"] == "uptrend"
    assert confirmed_trend(bars, "uptrend", replace(params, confirmation_closes=2))
    assert not confirmed_trend(bars, "uptrend", replace(params, confirmation_closes=3))
