"""合成账户与行情验证：ETF 研究不依赖持仓或交易过程。"""

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import delete

from app.composition import create_services
from app.config import SHANGHAI
from app.dao.market import MarketDao
from app.models import Baseline
from app.schemas.portfolio import HoldingsSnapshotInput
from app.schemas.research_targets import ResearchTargetInput
from app.schemas.workflow import AnalysisInput
from app.utils.database import write_transaction
from migrations.operations import migration_config, upgrade_database
from tests.research_helpers import MONDAY


def test_watch_unheld_etf_without_initializing_an_account(client):
    result = client.post(
        "/api/v1/research-targets", json={"symbol": "123456", "name": "合成研究标的"}
    )
    assert result.status_code == 200
    assert result.json()["created"] is True
    assert client.get("/api/v1/portfolio").json()["initialized"] is False
    assert client.get("/api/v1/ledger").json() == []
    research = client.get("/api/v1/market/123456/research")
    assert research.status_code == 200
    assert research.json()["bars"] == []
    context = client.get("/api/v1/workflow/context").json()
    assert [t["symbol"] for t in context["trends"]] == ["123456"]
    assert context["research_targets"][0]["name"] == "合成研究标的"
    assert "account" not in context


def test_retries_conflicts_and_removal_preserve_market_history(client, settings):
    payload = {"symbol": "123456", "name": "合成研究标的"}
    assert client.post("/api/v1/research-targets", json=payload).json()["created"] is True
    assert client.post("/api/v1/research-targets", json=payload).json()["created"] is False
    assert (
        client.post(
            "/api/v1/research-targets", json={**payload, "name": "不同的合成名称"}
        ).status_code
        == 409
    )
    day = (datetime.now(SHANGHAI) - timedelta(days=1)).date().isoformat()
    bars = [
        {
            "trade_date": day,
            "adjustment": adjustment,
            "open": "1",
            "high": "1",
            "low": "1",
            "close": "1",
            "volume": "100",
        }
        for adjustment in ("raw", "qfq")
    ]
    assert (
        client.post(
            "/api/v1/market/123456/import",
            json={"source": "synthetic-target-test-only", "bars": bars},
        ).status_code
        == 200
    )
    assert client.delete("/api/v1/research-targets/123456").json()["removed"] is True
    assert client.delete("/api/v1/research-targets/123456").json()["removed"] is False
    assert client.get("/api/v1/research-targets").json() == []
    assert client.get("/api/v1/market/123456/research").status_code == 409
    with closing(sqlite3.connect(settings.database_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM daily_bars WHERE symbol = '123456'").fetchone() == (
            2,
        )
    reactivated = client.post("/api/v1/research-targets", json=payload).json()["target"]
    assert reactivated["revision"] == 3
    assert len(client.get("/api/v1/market/123456/bars").json()["bars"]) == 1


@pytest.mark.parametrize("symbol,name", [("123", "合成"), ("123456", "   ")])
def test_invalid_target_input(client, symbol, name):
    assert (
        client.post("/api/v1/research-targets", json={"symbol": symbol, "name": name}).status_code
        == 422
    )


def test_initial_holdings_do_not_replace_an_existing_watchlist(client, baseline):
    payload = {"symbol": "123456", "name": "合成独立观察"}
    client.post("/api/v1/research-targets", json=payload)
    client.delete("/api/v1/research-targets/123456")
    assert client.post("/api/v1/portfolio/initialize", json=baseline).status_code == 201
    assert client.get("/api/v1/research-targets").json() == []


@pytest.mark.anyio
async def test_adding_more_than_fifty_targets_does_not_change_account(study, settings):
    services = create_services(study, settings)
    before = await services.portfolio.overview()
    new_symbols = [f"{200000 + index:06}" for index in range(52)]
    for symbol in new_symbols:
        await services.targets.add(ResearchTargetInput(symbol=symbol, name="合成观察"))
    assert await services.targets.remove(new_symbols[-1]) is True
    restored, created = await services.targets.add(
        ResearchTargetInput(symbol=new_symbols[-1], name="合成恢复标的")
    )
    assert created is True
    assert restored["revision"] == 3
    expected_symbols = ["515880", *new_symbols]
    assert [row["symbol"] for row in await services.targets.list()] == expected_symbols
    context = await services.workflow.context(now=MONDAY)
    assert [row["symbol"] for row in context["material_inventory"]["materials"]] == expected_symbols
    after = await services.portfolio.overview()
    assert before["cash_fen"] == after["cash_fen"]
    assert before["positions"] == after["positions"]
    assert await services.portfolio.ledger() == []


async def test_material_revisions_read_all_symbol_batches(study):
    dao = MarketDao(study)
    first_symbol = "200000"
    last_symbol = "515880"
    async with write_transaction(study):
        for symbol in (first_symbol, last_symbol):
            await dao.insert_sync_run(symbol, "success", "synthetic-batch-test", MONDAY.isoformat())

    symbols = [f"{200000 + index:06}" for index in range(500)] + [last_symbol]
    revisions = await dao.material_revisions(symbols, MONDAY)
    assert set(revisions["datasets"]) == {last_symbol}
    assert set(revisions["attempts"]) == {first_symbol, last_symbol}


@pytest.mark.anyio
async def test_ready_trend_report_requires_no_account_or_executed_records(study, settings):
    await study.rollback()
    async with study.begin():
        await study.execute(delete(Baseline))
    services = create_services(study, settings)
    result = await services.workflow.analyze_session(
        AnalysisInput(slot="premarket", request_id="synthetic-no-account-study"), now=MONDAY
    )
    assert result["report"]["status"] == "ready"
    assert "account" not in result["report"]
    assert "executed_records" not in result["report"]
    assert result["report"]["research_targets"][0]["symbol"] == "515880"


async def test_target_revision_invalidates_prepared_context_after_remove_and_readd(study, settings):
    services = create_services(study, settings)
    before = await services.workflow.prepare_context(now=MONDAY)
    previous = (await services.targets.list())[0]
    await services.targets.remove(previous["symbol"])
    await services.targets.add(
        ResearchTargetInput(symbol=previous["symbol"], name=previous["name"])
    )
    after = await services.workflow.prepare_context(now=MONDAY)
    assert before["context_version"] != after["context_version"]
    assert (
        services.workflow.context_bundle(before["context_version"])["research_targets"]
        == before["research_targets"]
    )


def test_migration_uses_latest_snapshot_without_rewriting_private_history(
    configured_settings, baseline
):
    command.upgrade(migration_config(configured_settings), "0002")
    snapshot = HoldingsSnapshotInput.model_validate(
        {
            **baseline,
            "request_id": "synthetic-migration-snapshot",
            "expected_account_version": "a" * 64,
            "evidence": [{"path": "private/synthetic.png", "sha256": "b" * 64}],
            "positions": [
                {
                    "symbol": "123456",
                    "name": "合成最新持仓",
                    "quantity": 200,
                    "total_cost_fen": 21000,
                    "reference_price": "1",
                }
            ],
        }
    ).model_dump_json()
    original = json.dumps(baseline)
    with closing(sqlite3.connect(configured_settings.database_path, autocommit=True)) as db:
        db.execute("INSERT INTO baseline VALUES (1, ?, ?)", (original, "2026-11-01T15:00:00+08:00"))
        db.execute(
            "INSERT INTO holdings_snapshots VALUES (1, ?, ?, 0, ?)",
            ("synthetic-migration-snapshot", snapshot, "2026-11-01T15:30:00+08:00"),
        )
    upgrade_database(configured_settings)
    with closing(sqlite3.connect(configured_settings.database_path)) as db:
        assert db.execute(
            "SELECT symbol, name, deleted_at IS NULL, revision FROM research_targets"
        ).fetchall() == [("123456", "合成最新持仓", 1, 1)]
        assert json.loads(db.execute("SELECT payload FROM baseline").fetchone()[0]) == json.loads(
            original
        )
        assert json.loads(
            db.execute("SELECT payload FROM holdings_snapshots").fetchone()[0]
        ) == json.loads(snapshot)
        assert db.execute("SELECT COUNT(*) FROM ledger_entries").fetchone() == (0,)
