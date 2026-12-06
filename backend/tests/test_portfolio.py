from datetime import datetime, timedelta

import pytest

from app.config import SHANGHAI


def record(occurred, **kwargs):
    return {"request_id": "request-000001", "occurred_at": occurred, **kwargs}


def test_uninitialized(client):
    assert client.get("/api/v1/portfolio").json()["initialized"] is False
    assert client.get("/api/v1/trends").json() == []


def test_initial_baseline_arithmetic(ready):
    p = ready.get("/api/v1/portfolio").json()
    assert p["total_assets_fen"] == 88500
    assert p["securities_value_fen"] == 87500
    assert p["unrealized_pnl_fen"] == -22500
    assert p["cash_fen"] == 1000
    assert all(x["price_date"] is None for x in p["positions"])


def test_baseline_cannot_overwrite(ready, baseline):
    assert ready.post("/api/v1/portfolio/initialize", json=baseline).status_code == 409


def test_deposit_is_not_profit(ready, occurred):
    r = ready.post("/api/v1/ledger", json=record(occurred, kind="deposit", amount_fen=500000))
    assert r.status_code == 200
    p = ready.get("/api/v1/portfolio").json()
    assert p["net_contributions_since_baseline_fen"] == 500000
    assert p["estimated_investment_change_since_baseline_fen"] == 0
    assert p["unrealized_pnl_fen"] == -22500


def test_duplicate_is_idempotent(ready, occurred):
    payload = record(occurred, kind="deposit", amount_fen=500000)
    assert ready.post("/api/v1/ledger", json=payload).json()["created"] is True
    assert ready.post("/api/v1/ledger", json=payload).json()["created"] is False
    assert len(ready.get("/api/v1/ledger").json()) == 1
    payload["amount_fen"] = 600000
    assert ready.post("/api/v1/ledger", json=payload).status_code == 409


def test_sell_reduces_cost_and_realizes_loss(ready, occurred):
    payload = record(
        occurred, kind="sell", symbol="515880", quantity=200, unit_price="0.5", fees_fen=100
    )
    assert ready.post("/api/v1/ledger", json=payload).status_code == 200
    p = ready.get("/api/v1/portfolio").json()
    assert p["positions"][0]["quantity"] == 800
    assert p["positions"][0]["total_cost_fen"] == 48000
    assert p["realized_pnl_since_baseline_fen"] == -2100
    assert p["estimated_investment_change_since_baseline_fen"] == -100


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "sell", "symbol": "515880", "quantity": 1001, "unit_price": "0.5"},
        {"kind": "buy", "symbol": "515880", "quantity": 1000, "unit_price": "0.5"},
        {"kind": "withdrawal", "amount_fen": 999999},
    ],
)
def test_reject_oversell_or_insufficient_cash(ready, occurred, payload):
    assert ready.post("/api/v1/ledger", json=record(occurred, **payload)).status_code == 409
    assert ready.get("/api/v1/ledger").json() == []


def test_future_event_rejected(ready):
    when = (datetime.now(SHANGHAI) + timedelta(days=1)).isoformat()
    assert (
        ready.post("/api/v1/ledger", json=record(when, kind="deposit", amount_fen=100)).status_code
        == 409
    )


def test_timezone_required(ready):
    assert (
        ready.post(
            "/api/v1/ledger", json=record("2026-01-01T10:00:00", kind="deposit", amount_fen=100)
        ).status_code
        == 422
    )


def test_dividend_is_not_contribution(ready, occurred):
    assert (
        ready.post(
            "/api/v1/ledger",
            json=record(occurred, kind="dividend", symbol="515880", amount_fen=1000),
        ).status_code
        == 200
    )
    p = ready.get("/api/v1/portfolio").json()
    assert p["net_contributions_since_baseline_fen"] == 0
    assert p["estimated_investment_change_since_baseline_fen"] == 1000


def test_reject_untrusted_origin(ready, occurred):
    response = ready.post(
        "/api/v1/ledger",
        headers={"origin": "https://untrusted.invalid"},
        json=record(occurred, kind="deposit", amount_fen=100),
    )
    assert response.status_code == 403


def test_preference_validation(ready):
    defaults = ready.get("/api/v1/preferences").json()
    assert defaults["monthly_min_fen"] == 0
    assert defaults["monthly_max_fen"] == 0
    assert defaults["max_drawdown_pct"] is None
    assert (
        ready.put(
            "/api/v1/preferences", json={"monthly_min_fen": 1000, "monthly_max_fen": 100}
        ).status_code
        == 422
    )
    response = ready.put("/api/v1/preferences", json={"monthly_min_fen": 1200})
    assert response.status_code == 200
    assert response.json()["monthly_max_fen"] == 1200
    assert ready.get("/api/v1/preferences").json() == response.json()


def test_preference_openapi_monthly_upper_bound(client):
    openapi = client.get("/openapi.json").json()
    operation = openapi["paths"]["/api/v1/preferences"]["put"]
    request = operation["requestBody"]["content"]["application/json"]["schema"]
    response = operation["responses"]["200"]["content"]["application/json"]["schema"]
    schemas = openapi["components"]["schemas"]
    request_schema = schemas[request["$ref"].rsplit("/", 1)[-1]]
    response_schema = schemas[response["$ref"].rsplit("/", 1)[-1]]

    assert "monthly_max_fen" not in request_schema.get("required", [])
    assert "default" not in request_schema["properties"]["monthly_max_fen"]
    assert "monthly_max_fen" in response_schema["required"]


def test_report_is_snapshot(ready):
    r = ready.post("/api/v1/reports")
    assert r.status_code == 201
    stored = ready.get(f"/api/v1/reports/{r.json()['id']}").json()
    assert stored["portfolio"]["total_assets_fen"] == 88500
    assert stored["trends"][0]["action"] == "await_data"
