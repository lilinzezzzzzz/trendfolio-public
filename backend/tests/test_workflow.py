"""仅使用合成账户、合成行情和受控时钟验证研究闭环。"""

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import event, select

from app.composition import create_services
from app.config import SHANGHAI, get_settings, load_settings
from app.dao.research import ResearchDao
from app.errors import DomainError
from app.infrastructure.files import FileStorage
from app.models import LedgerEntry
from app.providers.calendar import verified_calendar
from app.providers.market import parse_sina_quote
from app.schemas.market import MarketImport
from app.schemas.workflow import AnalysisInput, NoteInput
from app.utils.database import write_transaction
from tests.helpers import read_config, save_config

NOW = datetime(2026, 10, 23, 16, 0, tzinfo=SHANGHAI)


async def run(study, slot, now, request_id="test-analysis-0001", **kwargs):
    return (
        await create_services(study, get_settings()).workflow.analyze_session(
            AnalysisInput(slot=slot, request_id=request_id), now=now, **kwargs
        )
    )["report"]


async def material_at(study, now, monkeypatch):
    services = create_services(study, get_settings())
    expected = (await services.market.expected_session(now))[0]
    rows = []
    for adjustment in ("raw", "qfq"):
        for row in await services.market.bars_for("515880", adjustment):
            if row["trade_date"] <= expected:
                rows.append(
                    {
                        key: row[key]
                        for key in (
                            "trade_date",
                            "adjustment",
                            "open",
                            "high",
                            "low",
                            "close",
                            "volume",
                        )
                    }
                )
    with monkeypatch.context() as clock:
        clock.setattr("app.services.market.now_iso", lambda: now.isoformat())
        await services.market.replace_bars(
            "515880", MarketImport(source="synthetic-as-of-only", bars=rows), now=now
        )


@pytest.mark.parametrize("slot,hour,minute", [("premarket", 8, 45), ("close", 15, 30)])
async def test_session_cutoff_and_report(study, slot, hour, minute, monkeypatch):
    now = NOW.replace(hour=hour, minute=minute)
    await material_at(study, now, monkeypatch)
    report = await run(study, slot, now)
    assert report["status"] == "ready"
    expected = "2026-10-22" if slot == "premarket" else "2026-10-23"
    assert report["trends"][0]["data_as_of"] == expected
    assert "account" not in report
    assert "executed_records" not in report
    assert report["trends"][0]["action"] != "await_data"
    assert (get_settings().research.storage_path() / "reports" / f"{report['id']}.json").is_file()


async def test_midday_needs_timestamped_snapshot(study, monkeypatch):
    now = NOW.replace(hour=11, minute=40)
    await material_at(study, now, monkeypatch)
    missing = await run(study, "midday", now)
    assert missing["status"] == "needs_data"
    assert missing["trends"][0]["action"] == "await_data"
    fresh = {
        "515880": {
            "symbol": "515880",
            "price": "1.2",
            "as_of": "2026-10-23T11:30:00+08:00",
            "fetched_at": now.isoformat(),
            "source": "synthetic-only",
            "adjustment": "raw",
            "final_daily_bar": False,
            "timestamp_kind": "minute_bar_end",
        }
    }
    ready = await run(study, "midday", now, "test-analysis-0002", snapshots=fresh)
    assert ready["status"] == "ready"
    assert ready["trends"][0]["data_as_of"] == "2026-10-22"
    reused = await run(study, "midday", now + timedelta(minutes=1), "test-midday-reuse")
    assert reused["status"] == "ready"
    assert reused["intraday"] == ready["intraday"]
    stale = {"515880": {**fresh["515880"], "as_of": "2026-10-22T11:30:00+08:00"}}
    assert (await run(study, "midday", now, "test-analysis-0003", snapshots=stale))[
        "status"
    ] == "needs_data"


@pytest.mark.parametrize(
    "slot,now,status",
    [
        ("premarket", NOW, "outside_window"),
        ("close", NOW.replace(day=24), "skipped"),
    ],
)
async def test_wrong_window_and_weekend_do_not_produce_action(study, slot, now, status):
    item = await run(study, slot, now)
    assert item["status"] == status
    assert all(t["action"] == "await_data" for t in item["trends"])


async def test_sync_failure_degrades_even_if_cached_dates_match(study):
    item = await run(study, "close", NOW, sync_errors=["synthetic upstream failure"])
    assert item["status"] == "needs_data"
    assert item["quality_warnings"] == ["synthetic upstream failure"]


async def test_analysis_retry_and_conflicting_id(study):
    first = await run(study, "close", NOW)
    assert (await run(study, "close", NOW))["id"] == first["id"]
    with pytest.raises(DomainError, match="同一研究请求ID"):
        (await run(study, "premarket", NOW))
    assert len(await create_services(study, get_settings()).workflow.reports()) == 1


@pytest.mark.parametrize("change", ["scope", "market", "strategy", "calculation"])
def test_report_retry_after_inputs_change(client, settings, monkeypatch, change: str) -> None:
    path = "/api/v1/workflow/reports"
    request = {"slot": "close", "request_id": "synthetic-report-retry"}
    target = {"symbol": "515880", "name": "合成标的"}
    if change == "market":
        assert client.post("/api/v1/research-targets", json=target).status_code == 200
    first = client.post(path, json=request)
    assert first.status_code == 201
    assert first.json()["created"] is True
    original = first.json()["report"]

    if change == "scope":
        assert client.post("/api/v1/research-targets", json=target).status_code == 200
    elif change == "market":
        day = (datetime.now(SHANGHAI).date() - timedelta(days=1)).isoformat()
        bar = {
            "trade_date": day,
            "open": "1",
            "high": "1",
            "low": "1",
            "close": "1",
            "volume": "100",
        }
        data = {
            "source": "synthetic-retry",
            "bars": [{**bar, "adjustment": adjustment} for adjustment in ("raw", "qfq")],
        }
        assert client.post("/api/v1/market/515880/import", json=data).status_code == 200
    elif change == "strategy":
        url = "/api/v1/strategies/default"
        strategy = client.get(url).json()
        update = {
            "expected_generation": strategy["generation"],
            "name": strategy["name"],
            "description": strategy["description"],
            "symbols": strategy["symbols"],
            "markdown": "合成策略正文修订",
        }
        assert client.put(url, json=update).status_code == 200
    else:
        # 同步更新隔离配置文件与应用快照，确保进入幂等检查而非配置锁的变化检查。
        config = read_config(settings.source_file)
        params = config["research"]["strategy"]
        params["confirmation_closes"] = 2 if params["confirmation_closes"] != 2 else 3
        save_config(settings.source_file, config)
        monkeypatch.setattr(client.app.state, "settings", load_settings(settings.source_file))

    retry = client.post(path, json=request)
    if change in {"scope", "market"}:
        assert retry.status_code == 201
        assert retry.json()["created"] is False
        assert retry.json()["report"] == original
    else:
        assert retry.status_code == 409
        assert "同一研究请求ID" in retry.json()["message"]
    assert [row["id"] for row in client.get(path).json()] == [original["id"]]
    assert client.get(f"{path}/{original['id']}").json() == original


async def test_notes_plans_and_reviews_never_execute_trades(study):
    before = await create_services(study, get_settings()).portfolio.overview()
    note = NoteInput(
        request_id="test-plan-0001",
        category="plan",
        author="agent",
        body="合成待执行计划，不代表成交",
    )
    first = await create_services(study, get_settings()).workflow.add_note(note)
    assert (await create_services(study, get_settings()).workflow.add_note(note))[
        "created"
    ] is False
    assert (
        len((await create_services(study, get_settings()).workflow.context(NOW))["pending_plans"])
        == 1
    )
    review = NoteInput(
        request_id="test-review-0001",
        category="review",
        body="合成计划已撤销",
        resolves_note_id=first["note"]["id"],
    )
    (await create_services(study, get_settings()).workflow.add_note(review))
    assert (await create_services(study, get_settings()).workflow.context(NOW))[
        "pending_plans"
    ] == []
    assert list(await study.scalars(select(LedgerEntry))) == []
    assert (await create_services(study, get_settings()).portfolio.overview())[
        "positions"
    ] == before["positions"]


def test_real_record_api_refreshes_context_and_keeps_legacy_reports_separate(ready, occurred):
    before = ready.get("/api/v1/workflow/context").json()
    response = ready.post(
        "/api/v1/ledger",
        json={
            "request_id": "test-deposit-0001",
            "occurred_at": occurred,
            "kind": "deposit",
            "amount_fen": 10000,
        },
    )
    assert response.status_code == 200
    saved = json.loads(
        (get_settings().research.storage_path() / "current_context.json").read_text()
    )
    assert "account" not in saved
    assert saved["context_version"] == before["context_version"]
    assert "recent_executed_records" not in saved
    assert len(ready.get("/api/v1/ledger").json()) == 1
    note = ready.post(
        "/api/v1/workflow/notes", json={"request_id": "test-note-0001", "body": "合成研究笔记"}
    )
    assert note.status_code == 201
    report = ready.post(
        "/api/v1/workflow/reports", json={"request_id": "test-analysis-api1", "slot": "close"}
    )
    assert report.status_code == 201
    assert ready.get("/api/v1/reports").json() == []
    assert len(ready.get("/api/v1/workflow/reports").json()) == 1
    reference = ready.get("/api/v1/workflow/context").json()["recent_notes"][0]
    assert "body" not in reference
    assert json.loads(Path(reference["note_file"]).read_text())["body"] == "合成研究笔记"


def test_verified_calendar_holidays_weekends_and_year_boundary():
    calendar = verified_calendar(2026)
    assert date(2026, 10, 1) not in calendar.sessions
    assert date(2026, 10, 10) not in calendar.sessions
    assert date(2026, 10, 26) in calendar.sessions
    assert "sse.com.cn" in calendar.source
    with pytest.raises(DomainError, match="禁止把工作日"):
        verified_calendar(2099)


async def test_provider_quote_time_is_distinct_from_minute_bar_end(study, monkeypatch):
    fields = ["synthetic-test-only"] + ["1"] * 29 + ["2026-10-23", "11:34:59", "00", "metadata"]
    body = 'var hq_str_sh515880="' + ",".join(fields) + '";'
    now = NOW.replace(hour=11, minute=40)
    await material_at(study, now, monkeypatch)
    data = parse_sina_quote(body, "515880", now)
    assert data["timestamp_kind"] == "provider_quote_time"
    assert (await run(study, "midday", now, snapshots={"515880": data}))["status"] == "ready"
    with pytest.raises(DomainError, match="证券代码"):
        parse_sina_quote(body, "588170", now)


async def test_last_ready_report_survives_later_data_failure(study):
    first = await run(study, "close", NOW)
    later = await run(study, "close", NOW, "test-failure-later", sync_errors=["synthetic failure"])
    bundle = await create_services(study, get_settings()).workflow.context(NOW)
    assert bundle["recent_reports"][0]["id"] == later["id"]
    assert bundle["last_ready_report"]["id"] == first["id"]


async def test_context_keeps_large_evidence_separate_and_immutable(study):
    path = await create_services(study, get_settings()).workflow.export_context()
    saved = json.loads(path.read_text())
    assert "daily_evidence" not in saved
    assert len(saved["daily_evidence_summary"]["515880"]["qfq"]["recent_five"]) == 5
    evidence = get_settings().research.storage_path() / "evidence"
    files = list(evidence.glob("*.json"))
    assert len(files) == 1
    assert saved["market_evidence_file"] == str(files[0])
    files[0].write_text("{}")
    with pytest.raises(DomainError, match="证据文件被修改"):
        (await create_services(study, get_settings()).workflow.export_context())


async def test_research_context_and_reports_do_not_read_or_embed_account_data(
    study, settings, monkeypatch
):
    services = create_services(study, settings)
    private_marker = "synthetic-private-account-only"
    note = await services.workflow.add_note(
        NoteInput(
            request_id="synthetic-old-private-plan",
            category="plan",
            body=private_marker,
        )
    )
    dao = ResearchDao(study)
    async with write_transaction(dao.session):
        old_report = await dao.insert(
            {
                "kind": "session_analysis",
                "status": "ready",
                "slot": "close",
                "analysis_at": NOW.isoformat(),
                "request_id": "synthetic-old-private-report",
                "account": {"private_marker": private_marker},
                "recent_notes": [note["note"]],
                "executed_records": [{"note": private_marker}],
                "trends": [],
            },
            NOW.isoformat(),
        )
    initial_context = settings.research.storage_path().parent / "PROJECT_CONTEXT.md"
    initial_context.write_text(private_marker * 2000)

    def reject_account_queries(connection, cursor, statement, parameters, context, many):
        for table in ("baseline", "holdings_snapshots", "ledger_entries", "preferences"):
            assert f"FROM {table}" not in statement, statement

    def reject_private_text(storage, path):
        raise AssertionError(f"research must not read private text: {path}")

    monkeypatch.setattr(FileStorage, "read_optional_text", reject_private_text)
    engine = study.bind.sync_engine
    event.listen(engine, "before_cursor_execute", reject_account_queries)
    try:
        context = await services.workflow.prepare_context(now=NOW)
        report = await services.workflow.analyze_session(
            AnalysisInput(slot="close", request_id="synthetic-account-free-report"), now=NOW
        )
    finally:
        event.remove(engine, "before_cursor_execute", reject_account_queries)

    for value in (context, report["report"]):
        assert "account" not in value
        assert "baseline" not in value
        assert "executed_records" not in value
        assert private_marker not in json.dumps(value)
        assert value["pending_plans"][0]["id"] == note["note"]["id"]
        assert "body" not in value["pending_plans"][0]
    assert context["schema_version"] == "0.9.0"
    assert "holdings_snapshot_changed" not in context["context_changes"]
    assert context["last_ready_report"]["id"] == old_report.id
    assert "account" not in context["last_ready_report"]
    assert (await services.workflow.report(old_report.id))["account"] == {
        "private_marker": private_marker
    }
    assert json.loads(Path(context["pending_plans"][0]["note_file"]).read_text()) == note["note"]
