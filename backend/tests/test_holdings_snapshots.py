"""仅使用合成账户，验证明确确认持仓不会伪造成交或收益。"""

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest
from alembic import command
from fastapi.testclient import TestClient

from app.application import create_app
from app.composition import create_services
from app.config import SHANGHAI
from app.errors import DomainError
from app.schemas import EntryInput
from app.schemas.portfolio import HoldingsSnapshotInput
from app.schemas.research_targets import ResearchTargetInput
from migrations.operations import migration_config, upgrade_database


async def confirmation(services, request_id="synthetic-holdings-001"):
    return HoldingsSnapshotInput.model_validate(
        {
            "request_id": request_id,
            "expected_account_version": await services.portfolio.account_version(),
            "as_of_date": datetime.now(SHANGHAI).date(),
            "source": "synthetic-screenshot-test-only",
            "cash_fen": 50000,
            "reported_total_assets_fen": 85037,
            "evidence": [{"path": "private/synthetic-source.png", "sha256": "a" * 64}],
            "broker_performance": {
                "total_pnl_fen": -125000,
                "return_pct": "-12.5",
                "period_label": "全部盈亏（合成测试）",
                "source": "synthetic-performance-test-only",
                "submitted_on": datetime.now(SHANGHAI).date(),
            },
            "positions": [
                {
                    "symbol": "123456",
                    "name": "合成测试证券C",
                    "quantity": 200,
                    "reference_price": "1.25",
                    "total_cost_fen": 27000,
                    "quantity_is_inferred": True,
                },
                {
                    "symbol": "654321",
                    "name": "合成测试证券D",
                    "quantity": 50,
                    "reference_price": "2",
                    "total_cost_fen": 10500,
                },
            ],
        }
    )


@pytest.mark.anyio
async def test_confirmed_holdings_reach_api_and_research_without_rewriting_history(study, settings):
    services = create_services(study, settings)
    baseline = (await services.portfolio.get_baseline()).model_dump()
    await services.portfolio.add_entry(
        EntryInput(
            request_id="synthetic-before-snapshot",
            occurred_at=datetime.now(SHANGHAI) - timedelta(days=2),
            kind="deposit",
            amount_fen=1200,
        )
    )
    ledger = await services.portfolio.ledger()
    data = await confirmation(services)
    snapshot_id, created = await services.portfolio.accept_holdings_snapshot(data)
    assert created is True
    assert (await services.portfolio.get_baseline()).model_dump() == baseline
    assert await services.portfolio.ledger() == ledger
    assert [t["symbol"] for t in await services.targets.list()] == ["515880"]
    await services.targets.remove("515880")
    for p in data.positions:
        await services.targets.add(ResearchTargetInput(symbol=p.symbol, name=p.name))
    bundle = await services.workflow.context()
    assert set(bundle["daily_evidence"]) == {"123456", "654321"}
    assert {p["symbol"] for p in bundle["trends"]} == {"123456", "654321"}
    assert {p["symbol"] for p in await services.reports.trends()} == {"123456", "654321"}
    await services.market.known_symbol("123456")
    with TestClient(create_app(settings)) as client:
        result = client.get("/api/v1/portfolio")
        assert result.status_code == 200
        account = result.json()
        assert account["holdings_snapshot_id"] == str(snapshot_id)
        assert account["cash_fen"] == 50000
        assert account["total_assets_fen"] == 85000
        assert account["reported_total_assets_fen"] == 85037
        assert account["reported_assets_difference_fen"] == 37
        assert account["unrealized_pnl_fen"] == -2500
        assert account["broker_performance"]["total_pnl_fen"] == -125000
        assert account["broker_performance"]["return_pct"] == "-12.5"
        assert account["net_contributions_since_baseline_fen"] is None
        assert account["realized_pnl_since_baseline_fen"] is None
        assert account["estimated_investment_change_since_baseline_fen"] is None
        assert account["positions"][0]["quantity_is_inferred"] is True
        assert all(p["price_date"] is None for p in account["positions"])


@pytest.mark.anyio
async def test_confirmation_retries_and_same_id_conflicts(study, settings):
    portfolio = create_services(study, settings).portfolio
    data = await confirmation(create_services(study, settings))
    snapshot_id, _ = await portfolio.accept_holdings_snapshot(data)
    assert await portfolio.accept_holdings_snapshot(data) == (snapshot_id, False)
    with pytest.raises(DomainError, match="不同持仓快照"):
        await portfolio.accept_holdings_snapshot(data.model_copy(update={"cash_fen": 100}))


@pytest.mark.anyio
async def test_confirmation_rejects_changed_account_and_future_date(study, settings):
    services = create_services(study, settings)
    data = await confirmation(services)
    await services.portfolio.add_entry(
        EntryInput(
            request_id="synthetic-racing-deposit",
            occurred_at=datetime.now(SHANGHAI),
            kind="deposit",
            amount_fen=100,
        )
    )
    with pytest.raises(DomainError, match="账户已变化"):
        await services.portfolio.accept_holdings_snapshot(data)
    future = data.model_copy(
        update={"as_of_date": datetime.now(SHANGHAI).date() + timedelta(days=1)}
    )
    with pytest.raises(DomainError, match="晚于今天"):
        await services.portfolio.accept_holdings_snapshot(future)
    assert (await services.portfolio.account_identity())["holdings_snapshot_id"] is None


@pytest.mark.anyio
async def test_only_events_after_confirmation_change_current_holdings(study, settings):
    services = create_services(study, settings)
    await services.portfolio.accept_holdings_snapshot(await confirmation(services))
    with pytest.raises(DomainError, match="最新持仓确认之前"):
        await services.portfolio.add_entry(
            EntryInput(
                request_id="synthetic-backdated-event",
                occurred_at=datetime.now(SHANGHAI) - timedelta(seconds=1),
                kind="deposit",
                amount_fen=100,
            )
        )
    await services.portfolio.add_entry(
        EntryInput(
            request_id="synthetic-after-snapshot",
            occurred_at=datetime.now(SHANGHAI),
            kind="buy",
            symbol="123456",
            quantity=10,
            unit_price="1.30",
            fees_fen=2,
        )
    )
    account = await services.portfolio.overview()
    assert account["positions"][0]["quantity"] == 210
    assert account["positions"][0]["total_cost_fen"] == 28302
    assert account["cash_fen"] == 48698
    assert len(await services.portfolio.ledger()) == 1
    assert account["broker_performance"]["total_pnl_fen"] == -125000


@pytest.mark.anyio
async def test_new_confirmation_changes_account_identity_without_invalidating_research(
    study,
    settings,
):
    services = create_services(study, settings)
    await services.portfolio.accept_holdings_snapshot(await confirmation(services))
    before = await services.portfolio.account_identity()
    context_before = await services.workflow.prepare_context()
    await services.portfolio.accept_holdings_snapshot(
        await confirmation(services, "synthetic-holdings-002")
    )
    after = await services.portfolio.account_identity()
    context_after = await services.workflow.prepare_context()
    assert before["positions"] == after["positions"]
    assert before["cash_fen"] == after["cash_fen"]
    assert before != after
    assert context_before["context_version"] == context_after["context_version"]
    assert context_after["context_cache"]["reused"] is True


def test_snapshot_migration_preserves_existing_baseline_and_ledger(configured_settings, baseline):
    command.upgrade(migration_config(configured_settings), "0001")
    payload = json.dumps(baseline)
    with closing(sqlite3.connect(configured_settings.database_path, autocommit=True)) as db:
        db.execute("INSERT INTO baseline VALUES (1, ?, ?)", (payload, "2026-11-01T15:00:00+08:00"))
        db.execute(
            "INSERT INTO ledger_entries VALUES (1, ?, ?, ?, NULL, 0, '0', 0, 123, ?, ?)",
            (
                "synthetic-old-entry",
                "2026-01-02T10:00:00+08:00",
                "deposit",
                "synthetic",
                "2026-01-02T10:00:00+08:00",
            ),
        )
    upgrade_database(configured_settings)
    with closing(sqlite3.connect(configured_settings.database_path)) as db:
        assert json.loads(db.execute("SELECT payload FROM baseline").fetchone()[0]) == json.loads(
            payload
        )
        assert db.execute("SELECT amount_fen FROM ledger_entries").fetchone() == (123,)
        assert db.execute("SELECT COUNT(*) FROM holdings_snapshots").fetchone() == (0,)
        assert db.execute("SELECT COUNT(*) FROM research_targets").fetchone() == (2,)
