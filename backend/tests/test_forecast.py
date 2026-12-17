"""本地趋势外推与时序边界；价格和账户均为明确标记的合成数据。"""

import math
from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import delete, func, select, update

from app.clock import database_time
from app.composition import create_services
from app.config import SHANGHAI
from app.domain.forecast import calculate_forecasts, project_log_price
from app.errors import AppError
from app.models import CalendarRecord, DailyBar, LedgerEntry, SyncRun
from app.schemas.market import CalendarInput, MarketImport
from app.services.trend import TrendService
from tests.helpers import synthetic_row


def test_exponential_trend_has_known_forecasts_and_forward_diagnostics():
    forecasts = calculate_forecasts([math.exp(index * 0.001) for index in range(730)])
    assert [row.horizon_days for row in forecasts] == [5, 10, 20]
    assert [row.validation_count for row in forecasts] == [60, 55, 21]
    for row in forecasts:
        expected = round(math.expm1(row.horizon_days * 0.001) * 100, 2)
        assert row.projected_return_pct == expected
        assert row.reference_low_pct == expected
        assert row.reference_high_pct == expected
        assert row.direction == "up"
        assert row.mae_pct == 0
        assert row.improves_baseline is True


def test_flat_prices_are_finite_and_do_not_claim_baseline_improvement():
    for row in calculate_forecasts([1.0] * 730):
        assert row.projected_return_pct == 0
        assert row.direction == "flat"
        assert row.reference_low_pct == row.reference_high_pct == 0
        assert row.mae_pct == row.baseline_mae_pct == 0
        assert row.improves_baseline is False


def test_regression_never_reads_prices_after_its_origin():
    logs = [math.log(1 + index / 100 + math.sin(index) / 100) for index in range(250)]
    before = project_log_price(logs, 119, 20)
    logs[120:] = [1000.0] * 130
    assert project_log_price(logs, 119, 20) == before


def test_short_history_does_not_fabricate_reference_range_or_diagnostics():
    for row in calculate_forecasts([math.exp(index * 0.001) for index in range(80)]):
        assert row.reference_low_pct is None
        assert row.reference_high_pct is None
        assert row.mae_pct is row.baseline_mae_pct is row.improves_baseline is None


def test_price_scale_change_preserves_forecast_returns():
    prices = [math.exp(index * 0.001) for index in range(420)]
    assert calculate_forecasts(prices) == calculate_forecasts([price * 0.2 for price in prices])


@pytest.mark.parametrize("invalid", [0.0, -1.0, math.inf, math.nan])
def test_invalid_prices_are_rejected(invalid):
    with pytest.raises(ValueError, match="有限正数"):
        calculate_forecasts([1.0] * 60 + [invalid])


@pytest.fixture
async def forecast_services(study, settings):
    services = create_services(study, settings)
    now = datetime.now(SHANGHAI)
    cursor = now.date()
    if (now.hour, now.minute) < (15, 15):
        cursor -= timedelta(days=1)
    dates = []
    while len(dates) < 420:
        if cursor.weekday() < 5:
            dates.append(cursor)
        cursor -= timedelta(days=1)
    dates.reverse()
    await services.market.save_calendar(
        CalendarInput(
            source="synthetic-forecast-calendar-only",
            coverage_start=dates[0],
            coverage_end=now.date() + timedelta(days=30),
            sessions=dates,
        ),
    )
    rows = []
    for index, day in enumerate(dates):
        close = math.exp(index * 0.001)
        for adjustment in ("raw", "qfq"):
            # 合成 raw 在尾段折半，验证预测明确使用完整 qfq 而非 raw。
            value = close * (0.5 if adjustment == "raw" and index >= 390 else 1)
            rows.append(
                {
                    "trade_date": day,
                    "adjustment": adjustment,
                    "open": f"{value:.8f}",
                    "high": f"{value + 0.01:.8f}",
                    "low": f"{value - 0.01:.8f}",
                    "close": f"{value:.8f}",
                    "volume": "1000",
                }
            )
    await services.market.replace_bars(
        "515880",
        MarketImport(source="synthetic-forecast-only", bars=rows),
    )
    return services


async def test_forecast_endpoint_is_local_read_only_and_uses_qfq(
    forecast_services,
    client,
    study,
    monkeypatch,
):
    provider = AsyncMock(side_effect=AssertionError("forecast must not collect data"))
    monkeypatch.setattr("app.providers.market.MarketDataProvider.daily", provider)
    before = client.get("/api/v1/market/515880/research").json()
    assert before["forecast_method"] == {
        "name": "60 日对数趋势外推",
        "version": "log-trend-0.1.0",
    }
    for strategy_id in ("default", "forecast-log-trend"):
        url = f"/api/v1/strategies/{strategy_id}"
        document = client.get(url).json()
        fields = {name: document[name] for name in ("name", "description", "symbols")}
        edited = client.put(
            url,
            json={
                **fields,
                "expected_generation": document["generation"],
                "markdown": "合成说明：这份文档不参与预测拟合。",
            },
        )
        assert edited.status_code == 200
    ledger_count = await study.scalar(select(func.count()).select_from(LedgerEntry))
    snapshot_count = await study.scalar(select(func.count()).select_from(DailyBar))
    response = client.get(
        "/api/v1/market/515880/forecast",
        params={"expected_revision": before["revision"]},
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    result = response.json()
    assert result["status"] == "ready"
    assert result["method_version"] == before["forecast_method"]["version"]
    assert result["adjustment"] == "qfq"
    assert result["source_revision"] == before["revision"]
    assert [row["projected_return_pct"] for row in result["horizons"]] == [0.5, 1.01, 2.02]
    assert result["source"] == "synthetic-forecast-only"
    assert result["data_as_of"] == before["trend"]["data_as_of"]
    assert client.get("/api/v1/market/515880/research").json()["revision"] == before["revision"]
    assert await study.scalar(select(func.count()).select_from(LedgerEntry)) == ledger_count
    assert await study.scalar(select(func.count()).select_from(DailyBar)) == snapshot_count
    provider.assert_not_called()


async def test_stale_forecast_revision_is_rejected(forecast_services, client, study):
    before = client.get("/api/v1/market/515880/research").json()
    await study.execute(
        update(DailyBar).values(fetched_at=database_time("2099-01-01T00:00:00+08:00"))
    )
    await study.commit()
    response = client.get(
        "/api/v1/market/515880/forecast",
        params={"expected_revision": before["revision"]},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "FORECAST_STALE"


async def test_forecast_checks_revision_again_before_return(forecast_services, monkeypatch):
    snapshot = await forecast_services.trend.research_snapshot("515880")
    monkeypatch.setattr(
        forecast_services.trend,
        "research_snapshot",
        AsyncMock(side_effect=[snapshot, {**snapshot, "revision": "f" * 64}]),
    )
    with pytest.raises(AppError) as error:
        await forecast_services.trend.forecast("515880", snapshot["revision"])
    assert error.value.code == "FORECAST_STALE"


async def test_strategy_publication_during_forecast_rejects_result(
    forecast_services,
    client,
    monkeypatch,
):
    snapshot = client.get("/api/v1/market/515880/research").json()
    original = TrendService.forecast

    async def changing_strategy(self, symbol, expected_revision, now=None):
        result = await original(self, symbol, expected_revision, now)
        settings = client.app.state.settings.model_copy(deep=True)
        settings.research.strategy = settings.research.strategy.model_copy(
            update={"confirmation_closes": 3},
        )
        client.app.state.settings = settings
        return result

    monkeypatch.setattr(TrendService, "forecast", changing_strategy)
    response = client.get(
        "/api/v1/market/515880/forecast",
        params={"expected_revision": snapshot["revision"]},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "FORECAST_STALE"


@pytest.mark.parametrize(
    "problem",
    ["calendar", "gap", "source", "collection", "history", "vintage"],
)
async def test_quality_failures_block_forecasts(forecast_services, client, study, problem):
    if problem == "calendar":
        await study.execute(CalendarRecord.__table__.delete())
    elif problem == "history":
        query = (
            select(DailyBar.trade_date)
            .where(DailyBar.adjustment == "qfq")
            .order_by(DailyBar.trade_date)
        )
        dates = list(await study.scalars(query))
        await study.execute(delete(DailyBar).where(DailyBar.trade_date < dates[-30]))
    elif problem == "gap":
        row = await study.scalar(
            select(DailyBar)
            .where(DailyBar.adjustment == "qfq")
            .order_by(DailyBar.trade_date)
            .offset(100)
            .limit(1)
        )
        assert row is not None
        await study.delete(row)
    elif problem == "source":
        row = await study.scalar(select(DailyBar).where(DailyBar.adjustment == "qfq"))
        assert row is not None
        row.source = "synthetic-mixed-source"
    elif problem == "vintage":
        row = await study.scalar(select(DailyBar).where(DailyBar.adjustment == "qfq"))
        assert row is not None
        row.fetched_at = database_time("2099-01-01T00:00:00+08:00")
    else:
        study.add(
            synthetic_row(
                SyncRun,
                symbol="515880",
                status="failed",
                detail="synthetic-failure-only",
                created_at=datetime.now(SHANGHAI).isoformat(),
            ),
        )
    await study.commit()
    revision = client.get("/api/v1/market/515880/research").json()["revision"]
    response = client.get("/api/v1/market/515880/forecast", params={"expected_revision": revision})
    assert response.status_code == 200
    assert response.json()["status"] == "blocked"
    assert response.json()["horizons"] == []
    assert response.json()["warnings"]


async def test_incomplete_or_future_bars_never_enter_forecast(forecast_services, study):
    before = await forecast_services.trend.research_snapshot("515880")
    original = await forecast_services.trend.forecast("515880", before["revision"])
    last_bar = before["bars"][-1]
    day = (date.fromisoformat(last_bar["trade_date"]) + timedelta(days=1)).isoformat()
    fields = ("adjustment", "open", "high", "low", "close", "volume", "source", "fetched_at")
    row = {key: last_bar[key] for key in fields}
    row.update(high="999999", close="999998")
    study.add(synthetic_row(DailyBar, symbol="515880", trade_date=day, **row))
    await study.commit()
    current = await forecast_services.trend.research_snapshot("515880")
    result = await forecast_services.trend.forecast("515880", current["revision"])
    assert result.horizons == original.horizons
    assert result.data_as_of == original.data_as_of


def test_forecast_requires_valid_revision_and_observed_symbol(client):
    assert client.get("/api/v1/market/515880/forecast").status_code == 422
    assert (
        client.get(
            "/api/v1/market/515880/forecast",
            params={"expected_revision": "invalid"},
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/v1/market/123456/forecast",
            params={"expected_revision": "0" * 64},
        ).status_code
        == 409
    )
