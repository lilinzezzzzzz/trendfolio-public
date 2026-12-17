from datetime import date, datetime, timedelta

from app.config import SHANGHAI
from app.domain.indicators import moving_average
from app.domain.trend import classify


def synthetic_bars(direction=1, count=100):
    start = datetime.now(SHANGHAI).date() - timedelta(days=180)
    days = []
    while len(days) < count:
        if start.weekday() < 5:
            days.append(start)
        start += timedelta(days=1)
    return [
        {
            "trade_date": d.isoformat(),
            "open": str(round(2 + direction * i * 0.005, 6)),
            "high": str(round(2.01 + direction * i * 0.005, 6)),
            "low": str(round(1.99 + direction * i * 0.005, 6)),
            "close": str(round(2 + direction * i * 0.005, 6)),
            "volume": "1000",
        }
        for i, d in enumerate(days)
    ]


def paired(bars):
    return [{**bar, "adjustment": adjustment} for adjustment in ["raw", "qfq"] for bar in bars]


def test_monotonic_up_and_down(configured_settings):
    assert (
        classify(synthetic_bars(1), parameters=configured_settings.research.strategy.parameters())[
            "state"
        ]
        == "uptrend"
    )
    assert (
        classify(synthetic_bars(-1), parameters=configured_settings.research.strategy.parameters())[
            "state"
        ]
        == "downtrend"
    )


def test_insufficient_history(configured_settings):
    assert (
        classify(
            synthetic_bars(count=20), parameters=configured_settings.research.strategy.parameters()
        )["state"]
        == "unknown"
    )
    assert moving_average([1, 2, 3, 4], 3) == [None, None, 2, 3]


def test_market_requires_raw_and_qfq(ready):
    bars = [{**b, "adjustment": "qfq"} for b in synthetic_bars()]
    assert (
        ready.post(
            "/api/v1/market/515880/import", json={"source": "test-only", "bars": bars}
        ).status_code
        == 409
    )


def test_unknown_calendar_blocks_action(ready):
    response = ready.post(
        "/api/v1/market/515880/import",
        json={"source": "test-only", "bars": paired(synthetic_bars())},
    )
    assert response.status_code == 200, response.text
    row = ready.get("/api/v1/trends").json()[0]
    assert row["state"] == "uptrend"
    assert row["action"] == "await_data"
    assert row["is_current_verified"] is False


def test_invalid_ohlc_rejected(ready):
    bars = paired(synthetic_bars())
    bars[0]["high"] = "0.01"
    assert (
        ready.post(
            "/api/v1/market/515880/import", json={"source": "test-only", "bars": bars}
        ).status_code
        == 422
    )


def test_duplicate_history_rejected(ready):
    bars = paired(synthetic_bars())
    bars.append(bars[0])
    assert (
        ready.post(
            "/api/v1/market/515880/import", json={"source": "test-only", "bars": bars}
        ).status_code
        == 409
    )


def test_future_history_rejected(ready):
    bars = paired(synthetic_bars(count=1))
    for b in bars:
        b["trade_date"] = (datetime.now(SHANGHAI).date() + timedelta(days=1)).isoformat()
    assert (
        ready.post(
            "/api/v1/market/515880/import", json={"source": "test-only", "bars": bars}
        ).status_code
        == 409
    )


def test_csv_import_and_invalid_data_retains_previous(ready):
    header = "trade_date,adjustment,open,high,low,close,volume"
    bars = paired(synthetic_bars())
    body = header + "\n" + "\n".join(",".join(str(b[k]) for k in header.split(",")) for b in bars)
    response = ready.post(
        "/api/v1/market/515880/import-csv?source=test-csv",
        content=body,
        headers={"content-type": "text/csv"},
    )
    assert response.status_code == 200
    assert len(ready.get("/api/v1/market/515880/bars").json()["bars"]) == 100
    duplicate = header + ",close\n" + "\n".join(f"{line},1" for line in body.splitlines()[1:])
    rejected = ready.post(
        "/api/v1/market/515880/import-csv?source=test-csv",
        content=duplicate,
    )
    assert rejected.status_code == 409
    assert "CSV列" in rejected.json()["message"]
    ready.post("/api/v1/market/515880/import", json={"source": "invalid", "bars": []})
    assert len(ready.get("/api/v1/market/515880/bars").json()["bars"]) == 100


def test_calendar_coverage_freshness_and_gap(ready):
    bars = synthetic_bars(-1)
    response = ready.post(
        "/api/v1/market/515880/import", json={"source": "test-only", "bars": paired(bars)}
    )
    assert response.status_code == 200
    # 仅使用合成测试日历，不以工作日规则伪造实际交易日历。
    calendar = {
        "source": "synthetic-unit-test-only",
        "coverage_start": bars[0]["trade_date"],
        "coverage_end": datetime.now(SHANGHAI).date().isoformat(),
        "sessions": [b["trade_date"] for b in bars],
    }
    assert ready.put("/api/v1/calendar", json=calendar).status_code == 200
    t = ready.get("/api/v1/trends").json()[0]
    assert t["action"] == "review_reduce"
    assert t["confirmed"] is True
    # 日历中多声明一个已结束的交易日，会使现有行情过期并停止输出仓位动作。
    extra = (date.fromisoformat(bars[-1]["trade_date"]) + timedelta(days=1)).isoformat()
    calendar["sessions"].append(extra)
    ready.put("/api/v1/calendar", json=calendar)
    assert ready.get("/api/v1/trends").json()[0]["action"] == "await_data"


def test_market_failure_does_not_fake_data(ready):
    # 行情依赖为可选项，单元测试不得访问网络。
    import unittest.mock as mock

    with mock.patch(
        "app.infrastructure.processes.run_provider", new=mock.AsyncMock(side_effect=TimeoutError())
    ):
        response = ready.post("/api/v1/market/515880/sync")
    assert response.status_code == 409
    assert ready.get("/api/v1/market/515880/bars").json()["bars"] == []
    assert ready.get("/api/v1/sync-runs").json()[0]["status"] == "failed"
