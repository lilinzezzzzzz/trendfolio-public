"""用合成配置、账户和行情覆盖 Service review 的边界问题。"""

import json
from datetime import date
from pathlib import Path
from unittest.mock import create_autospec

import pytest
from anyio import to_thread
from sqlalchemy import text
from sqlalchemy.orm import SessionTransactionOrigin

from app.composition import create_services
from app.config import load_settings
from app.dependencies import new_market_service, new_portfolio_service
from app.research_runtime import research_session
from app.schemas.market import CalendarInput
from app.schemas.workflow import AnalysisInput, NoteInput
from app.services import trend as trend_module
from app.services.market import MarketService
from app.services.portfolio import PortfolioService
from migrations.operations import upgrade_database
from tests.helpers import read_config, save_config, write_config
from tests.research_helpers import MONDAY


async def test_explicit_factory_settings_are_isolated_from_ambient_context(tmp_path):
    config_file = write_config(tmp_path / "synthetic-explicit-profile")
    data = read_config(config_file)
    data["research"]["context_note_limit"] = 1
    save_config(config_file, data)
    explicit = load_settings(config_file)
    await to_thread.run_sync(upgrade_database, explicit)
    async with research_session(explicit) as session:
        services = create_services(session, explicit)
        for index in range(2):
            await services.workflow.add_note(
                NoteInput(request_id=f"synthetic-explicit-{index}", body=f"合成笔记{index}")
            )
        context = await services.workflow.prepare_context(now=MONDAY)
        assert len(context["recent_notes"]) == 1
        reference = context["recent_notes"][0]
        assert "body" not in reference
        assert json.loads(Path(reference["note_file"]).read_text())["body"] == "合成笔记1"
        assert (explicit.research.storage_path() / "current_context.json").is_file()


def test_market_service_override_reaches_trend_collaborator(client):
    market = create_autospec(MarketService, instance=True)
    market.bars_for.return_value = [
        {
            "trade_date": "2026-01-02",
            "adjustment": "qfq",
            "open": "2",
            "high": "2",
            "low": "2",
            "close": "2",
            "volume": "100",
            "source": "synthetic-injected-service-only",
            "fetched_at": "2026-01-02T16:00:00+08:00",
        }
    ]
    market.expected_session.return_value = ("2026-01-02", None)
    market.research_scope_revision.return_value = {"515880": 1}
    market.calendar.return_value = CalendarInput(
        source="synthetic-injected-calendar-only",
        coverage_start=date(2026, 1, 1),
        coverage_end=date(2026, 12, 31),
        sessions=[date(2026, 1, 2)],
    )
    client.app.dependency_overrides[new_market_service] = lambda: market
    try:
        response = client.get("/api/v1/market/515880/research")
        assert response.status_code == 200
        assert response.json()["bars"][0]["close"] == "2"
        market.known_symbol.assert_awaited_once_with("515880")
        market.bars_for.assert_awaited_once_with("515880")
    finally:
        client.app.dependency_overrides.clear()


def test_portfolio_service_override_reaches_report_collaborator(client):
    portfolio = create_autospec(PortfolioService, instance=True)
    portfolio.get_current_basis.return_value = None
    portfolio.overview.return_value = {"initialized": False, "marker": "synthetic-replacement"}
    portfolio.preferences.return_value = {}
    portfolio.ledger.return_value = []
    client.app.dependency_overrides[new_portfolio_service] = lambda: portfolio
    try:
        response = client.get("/api/v1/export")
        assert response.status_code == 200
        assert response.json()["portfolio"]["marker"] == "synthetic-replacement"
        portfolio.overview.assert_awaited_once()
        portfolio.get_current_basis.assert_not_awaited()
    finally:
        client.app.dependency_overrides.clear()


async def test_fresh_reads_preserve_explicit_caller_transaction(study, settings):
    services = create_services(study, settings)
    await study.rollback()
    async with study.begin():
        await study.execute(text("CREATE TABLE synthetic_caller_probe (value TEXT)"))
        await study.execute(text("INSERT INTO synthetic_caller_probe VALUES ('owned')"))
        with pytest.raises(RuntimeError, match="idle session"):
            await services.workflow.export_context(now=MONDAY)
        assert study.in_transaction()
        assert await study.scalar(text("SELECT value FROM synthetic_caller_probe")) == "owned"


async def test_manual_analysis_keeps_private_io_outside_write_transaction(
    study, settings, monkeypatch
):
    services = create_services(study, settings)
    original_research = trend_module.build_snapshot
    reads = []

    def check_transaction():
        transaction = study.get_transaction()
        assert (
            transaction is None
            or transaction.sync_transaction.origin is not SessionTransactionOrigin.BEGIN
        )

    def research(*args, **kwargs):
        check_transaction()
        reads.append(True)
        return original_research(*args, **kwargs)

    monkeypatch.setattr(trend_module, "build_snapshot", research)
    result = await services.workflow.analyze_session(
        AnalysisInput(slot="premarket", request_id="synthetic-manual-io"), now=MONDAY
    )
    await services.workflow.add_note(
        NoteInput(
            request_id="synthetic-manual-io-note",
            body="合成手动笔记",
            based_on_report_id=result["report"]["id"],
        )
    )
    assert reads


def test_report_business_errors_keep_existing_http_contract(client):
    missing = client.get("/api/v1/reports/00000000-0000-7000-8000-000000999999")
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"
    assert missing.json()["message"] == "报告不存在"
    assert missing.json()["details"] == []
    assert missing.json()["request_id"]

    note = client.post(
        "/api/v1/workflow/notes",
        json={"request_id": "synthetic-wrong-report-kind", "body": "合成笔记"},
    )
    assert note.status_code == 201
    wrong_kind = client.get(f"/api/v1/reports/{note.json()['note']['id']}")
    assert wrong_kind.status_code == 404
    assert wrong_kind.json()["code"] == "NOT_FOUND"
    assert wrong_kind.json()["message"] == "请通过研究工作流入口读取这类记录"
    assert (
        client.get("/api/v1/workflow/reports/00000000-0000-7000-8000-000000999999").status_code
        == 409
    )

    report = client.post("/api/v1/reports")
    assert report.status_code == 201
    assert client.get(f"/api/v1/reports/{report.json()['id']}").json() == report.json()["payload"]


async def test_archive_preserves_full_notes_and_reports_while_trimming_context(study, settings):
    services = create_services(study, settings)
    notes = []
    for index in range(settings.research.context_note_limit + 1):
        result = await services.workflow.add_note(
            NoteInput(request_id=f"synthetic-archive-note-{index}", body=f"合成正文 {index}")
        )
        notes.append(result["note"])
    result = await services.workflow.analyze_session(
        AnalysisInput(slot="premarket", request_id="synthetic-archive-analysis"),
        now=MONDAY,
    )
    directory = settings.research.storage_path()
    saved = json.loads((directory / "current_context.json").read_text())
    assert len(saved["recent_notes"]) == settings.research.context_note_limit
    assert "recent_notes" not in saved["recent_reports"][0]
    assert (
        json.loads((directory / "reports" / f"{result['report']['id']}.json").read_text())
        == result["report"]
    )
    assert [note["id"] for note in result["report"]["recent_notes"]] == [
        note["id"] for note in reversed(notes)
    ]
    assert all("body" not in note for note in result["report"]["recent_notes"])
    for note in notes:
        assert json.loads((directory / "notes" / f"{note['id']}.json").read_text()) == note
