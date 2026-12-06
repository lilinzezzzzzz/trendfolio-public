"""用合成日线校验共享口径、已收盘闸门及采集失败呈现。"""

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import update

from app.clock import database_time
from app.composition import create_services
from app.config import SHANGHAI, get_settings
from app.domain.indicators import calculate
from app.domain.trend import classify
from app.models import DailyBar, SyncRun
from tests.helpers import synthetic_row

NOW = datetime(2026, 10, 23, 16, 0, tzinfo=SHANGHAI)


def sample(count=65):
    return [
        {
            "trade_date": (date(2026, 1, 1) + timedelta(days=i)).isoformat(),
            "open": str(10 + i),
            "close": str(10 + i),
            "high": str(12 + i),
            "low": str(9 + i),
            "volume": str(i + 1),
        }
        for i in range(count)
    ]


def test_known_averages_levels_and_prior_volume():
    bars = sample()
    bars[-1]["volume"] = "1000"
    result = calculate(bars)
    assert [result.metrics[f"ma{n}"] for n in (5, 10, 20, 30, 60)] == [
        72,
        69.5,
        64.5,
        59.5,
        44.5,
    ]
    assert result.rows[28].ma30 is None
    assert result.rows[29].ma30 == 24.5
    assert result.metrics["volume_mean20_prior"] == 54.5
    assert result.metrics["volume_ratio20"] == 18.3486
    level20, level60 = result.key_levels
    assert (level20.high, level20.low) == (76, 54)
    assert (level60.high, level60.low) == (76, 14)
    assert level20.high_date == bars[-1]["trade_date"]
    assert level20.low_date == bars[-20]["trade_date"]
    assert level20.distance_high_pct == -2.6316


@pytest.mark.parametrize("window", [5, 10, 20, 30, 60])
def test_full_window_required(window):
    assert calculate(sample(window - 1)).metrics[f"ma{window}"] is None
    assert calculate(sample(window)).metrics[f"ma{window}"] is not None


def test_volume_warmup_zero_denominator_and_level_ties():
    assert calculate(sample(20)).metrics["volume_mean20_prior"] is None
    bars = sample(21)
    for bar in bars:
        bar.update(high="100", low="1", volume="0")
    result = calculate(bars)
    assert result.metrics["volume_mean20_prior"] == 0
    assert result.metrics["volume_ratio20"] is None
    assert result.key_levels[0].high_date == bars[-1]["trade_date"]
    assert result.key_levels[0].low_date == bars[-1]["trade_date"]
    assert result.key_levels[1].high is None
    assert calculate([]).metrics["ma5"] is None


def test_later_prices_and_volume_do_not_change_earlier_points():
    bars = sample()
    prefix = calculate(bars[:40])
    bars[-1].update(close="10000", high="10001", volume="1000000")
    full = calculate(bars)
    assert full.rows[:40] == prefix.rows
    assert full.rows[-1].volume_mean20_prior == 54.5


async def test_midday_and_future_rows_are_excluded_from_shared_evidence(study):
    complete = await create_services(study, get_settings()).market.bars_for("515880")
    midday = await create_services(study, get_settings()).trend.research_snapshot(
        "515880", NOW.replace(hour=11, minute=40)
    )
    assert midday["trend"]["data_as_of"] == "2026-10-22"
    assert midday["trend"]["market_status"]["excluded_bar_count"] == 1
    assert [row["trade_date"] for row in midday["bars"]] == [
        row["trade_date"] for row in complete[:-1]
    ]
    assert (
        midday["trend"]["metrics"]
        == classify(complete[:-1], parameters=get_settings().research.strategy.parameters())[
            "metrics"
        ]
    )
    assert midday["trend"]["action"] != "await_data"
    original = complete[-1]
    for day in ("2026-10-24", "2026-10-26"):
        study.add(
            synthetic_row(
                DailyBar, symbol="515880", **{**original, "trade_date": day, "high": "9999"}
            )
        )
    (await study.commit())
    sunday = await create_services(study, get_settings()).trend.research_snapshot(
        "515880", NOW.replace(day=25)
    )
    assert sunday["trend"]["market_status"]["excluded_bar_count"] == 2
    assert sunday["trend"]["key_levels"][0]["high"] != 9999


async def test_collection_failure_gates_action_and_recovery_preserves_history(study):
    fetched = (NOW - timedelta(minutes=10)).isoformat()
    (await study.execute(update(DailyBar).values(fetched_at=database_time(fetched))))
    study.add(
        synthetic_row(
            SyncRun,
            symbol="515880",
            status="failed",
            detail="synthetic timeout only",
            created_at=NOW.isoformat(),
        )
    )
    (await study.commit())
    failed = await create_services(study, get_settings()).trend.research_snapshot("515880", NOW)
    assert failed["trend"]["market_status"]["cached_after_failure"] is True
    assert failed["trend"]["market_status"]["collection"]["detail"] == "synthetic timeout only"
    assert failed["trend"]["action"] == "await_data"
    assert failed["trend"]["state"] == "uptrend"
    study.add(
        synthetic_row(
            SyncRun,
            symbol="515880",
            status="success",
            detail="synthetic recovery only",
            created_at=(NOW + timedelta(minutes=1)).isoformat(),
        )
    )
    (await study.commit())
    recovered = await create_services(study, get_settings()).trend.research_snapshot(
        "515880", NOW + timedelta(minutes=2)
    )
    assert recovered["trend"]["market_status"]["status"] == "ready"
    assert recovered["bars"] == failed["bars"]
    # 新导入数据不会继承更早一次采集的状态。
    (
        await study.execute(
            update(DailyBar).values(fetched_at=database_time(NOW + timedelta(minutes=3)))
        )
    )
    (await study.commit())
    imported = await create_services(study, get_settings()).trend.research_snapshot(
        "515880", NOW + timedelta(minutes=4)
    )
    assert imported["trend"]["market_status"]["collection"]["status"] == "unrecorded"


async def test_context_and_export_reuse_chart_indicators(study):
    chart = await create_services(study, get_settings()).trend.research_snapshot("515880", NOW)
    context = await create_services(study, get_settings()).workflow.context(NOW)
    assert context["trends"][0] == chart["trend"]
    assert context["daily_evidence"]["515880"]["qfq"] == chart["bars"][-120:]
    path = await create_services(study, get_settings()).workflow.export_context(now=NOW)
    saved = json.loads(path.read_text())
    assert saved["trends"][0] == chart["trend"]
    assert saved["daily_evidence_summary"]["515880"]["qfq"]["recent_five"] == chart["bars"][-5:]


def test_research_endpoint_matches_context_and_legacy_trends(ready):
    bars = sample()
    days = []
    day = datetime.now(SHANGHAI).date() - timedelta(days=1)
    while len(days) < len(bars):
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    for bar, day in zip(bars, reversed(days), strict=True):
        bar["trade_date"] = day.isoformat()
    paired = [
        {
            **bar,
            **{
                key: str(float(bar[key]) * (2 if adjustment == "raw" else 1))
                for key in ("open", "high", "low", "close")
            },
            "adjustment": adjustment,
        }
        for adjustment in ("raw", "qfq")
        for bar in bars
    ]
    assert (
        ready.post(
            "/api/v1/market/515880/import",
            json={"source": "synthetic-indicator-test-only", "bars": paired},
        ).status_code
        == 200
    )
    snapshot = ready.get("/api/v1/market/515880/research")
    assert snapshot.status_code == 200
    snapshot = snapshot.json()
    legacy = ready.get("/api/v1/trends").json()[0]
    context = ready.get("/api/v1/workflow/context").json()
    evidence = json.loads(Path(context["market_evidence_file"]).read_text())["daily_evidence"]
    for key in ("metrics", "key_levels", "indicator_contract", "market_status"):
        assert snapshot["trend"][key] == legacy[key] == context["trends"][0][key]
    assert evidence["515880"]["qfq"] == snapshot["bars"]
    assert snapshot["bars"][-1]["ma5"] == snapshot["trend"]["metrics"]["ma5"]
    assert snapshot["bars"][-1]["ma30"] == snapshot["trend"]["metrics"]["ma30"] == 59.5
    assert snapshot["trend"]["indicator_contract"]["ma_windows"] == [5, 10, 20, 30, 60]
    assert evidence["515880"]["raw"][-1]["close"] == "148.0"
    assert snapshot["bars"][-1]["close"] == "74.0"
    assert "account" not in context
    for row in paired:
        if row["adjustment"] == "qfq":
            for key in ("open", "high", "low", "close"):
                row[key] = str(float(row[key]) / 2)
    assert (
        ready.post(
            "/api/v1/market/515880/import",
            json={"source": "synthetic-new-qfq-vintage-only", "bars": paired},
        ).status_code
        == 200
    )
    revised = ready.get("/api/v1/market/515880/research").json()
    assert len(revised["bars"]) == len(snapshot["bars"])
    assert revised["trend"]["metrics"]["ma5"] == snapshot["trend"]["metrics"]["ma5"] / 2
    assert revised["trend"]["metrics"]["ma30"] == snapshot["trend"]["metrics"]["ma30"] / 2
    assert (
        ready.get("/api/v1/workflow/context").json()["trends"][0]["metrics"]
        == revised["trend"]["metrics"]
    )
    assert ready.get("/api/v1/market/999999/research").status_code == 409
