"""仅使用合成资料，验证取数复用、版本失效与上下文组织。"""

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal
from unittest.mock import AsyncMock, Mock

import pytest
from alembic import command
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.clock import database_time
from app.composition import Services, create_services
from app.config import SHANGHAI, Settings, load_settings
from app.errors import CollectionError, DomainError, StateConflict
from app.infrastructure.database import create_database_engine
from app.models import DailyBar, MarketVersion, ResearchReport
from app.providers.hithink import NetValue
from app.providers.market import MarketDataProvider
from app.providers.volume_price import MinuteSources
from app.resources import get_market_provider
from app.resources import get_settings as http_settings
from app.schemas.market import BarInput, MarketImport
from app.schemas.research import IndicatorContract
from app.schemas.research_targets import ResearchTargetInput
from app.schemas.workflow import AnalysisInput
from app.services.volume_price import VolumeRequest, WindowCollector
from migrations.operations import migration_config, upgrade_database
from tests.helpers import read_config, save_config
from tests.research_helpers import MONDAY


@pytest.fixture
async def reusable(study, settings, monkeypatch):
    # 受控历史研究时钟，避免将测试机器当前采集时间带入合成盘前上下文。
    await study.rollback()
    async with study.begin():
        await study.execute(
            update(DailyBar).values(fetched_at=database_time("2026-10-23T16:00:00+08:00"))
        )
        await study.execute(
            update(MarketVersion).values(updated_at=database_time("2026-10-23T16:00:00+08:00"))
        )
    monkeypatch.setattr("app.services.market.now_iso", lambda: MONDAY.isoformat(timespec="seconds"))
    provider = AsyncMock(spec=MarketDataProvider)
    provider.daily.side_effect = AssertionError("valid synthetic data must not be fetched again")
    provider.snapshot.side_effect = AssertionError("daily preparation must not fetch quotes")
    services = create_services(study, settings, market_provider=provider)
    return services, provider


async def import_payload(services, source="synthetic-refill-only", count=None, close=None):
    raw = await services.market.bars_for("515880", "raw")
    qfq = await services.market.bars_for("515880", "qfq")
    rows = []
    for series in (raw, qfq):
        for row in series[-count:] if count else series:
            values = {
                k: row[k]
                for k in ("trade_date", "adjustment", "open", "high", "low", "close", "volume")
            }
            if close:
                values.update(open=close, high=close, low=close, close=close)
            rows.append(values)
    return MarketImport.model_validate({"source": source, "bars": rows})


async def test_indicator_upgrade_invalidates_context_without_refetching(reusable, monkeypatch):
    services, provider = reusable

    class LegacyIndicatorContract(IndicatorContract):
        version: Literal["daily-indicators-0.1.0"] = "daily-indicators-0.1.0"
        ma_windows: tuple[int, ...] = (5, 10, 20, 60)

    with monkeypatch.context() as previous:
        previous.setattr("app.services.workflow.IndicatorContract", LegacyIndicatorContract)
        previous.setattr("app.domain.trend_snapshot.IndicatorContract", LegacyIndicatorContract)
        old = await services.workflow.prepare_context(now=MONDAY)
    current = await services.workflow.prepare_context(now=MONDAY)
    assert current["context_version"] != old["context_version"]
    assert current["context_cache"]["reused"] is False
    assert current["trends"][0]["indicator_contract"]["version"] == "daily-indicators-0.4.0"
    assert current["trends"][0]["metrics"]["ma30"] is not None
    assert services.workflow.context_bundle(old["context_version"]) == {
        key: value for key, value in old.items() if key != "context_cache"
    }
    assert (await services.workflow.prepare_context(now=MONDAY))["context_cache"]["reused"] is True
    provider.daily.assert_not_awaited()


async def test_unused_hithink_settings_preserve_context_and_minute_evidence(
    reusable, study, settings, monkeypatch, tmp_path
):
    services, provider = reusable
    day = MONDAY.date()
    now = MONDAY.replace(hour=10, minute=30)

    async def synthetic_minutes(symbol, days, times, **kwargs):
        return {
            "source": "synthetic",
            "fetched_at": now.isoformat(),
            "sessions": {
                date: {
                    minute: dict(open=1, high=1, low=1, close=1, volume=100, amount=100)
                    for minute in times
                }
                for date in days
            },
            "auctions": {date: {"volume": 0, "amount": 0} for date in days},
        }

    tdx = AsyncMock(side_effect=synthetic_minutes)
    eastmoney = AsyncMock(side_effect=synthetic_minutes)
    monkeypatch.setattr(MinuteSources, "tdx", tdx)
    monkeypatch.setattr(MinuteSources, "eastmoney", eastmoney)
    first = await services.workflow.prepare_context(now=now)
    request = VolumeRequest(symbol="515880", day=day, slot="intraday", cutoff="10:30", now=now)
    original = await WindowCollector(settings, first, request).collect()
    assert original["status"] == "ready"

    changed = settings.model_copy(deep=True)
    hithink = changed.research.data.sources.hithink
    hithink.enabled = not hithink.enabled
    hithink.credentials_file = str(tmp_path / "synthetic.credentials.toml")
    workflow = create_services(study, changed, market_provider=provider).workflow
    second = await workflow.prepare_context(now=now)
    assert second["context_version"] == first["context_version"]
    assert second["context_cache"]["reused"]
    reused = await WindowCollector(changed, second, request).collect()
    assert reused["cache_hit"]
    assert reused["evidence_sha256"] == original["evidence_sha256"]
    tdx.assert_awaited_once()
    eastmoney.assert_awaited_once()


async def test_valid_daily_data_is_reused_without_a_provider_call(reusable):
    services, provider = reusable
    first = await services.workflow_data.sync(now=MONDAY)
    second = await services.workflow_data.sync(now=MONDAY + timedelta(minutes=1))
    assert first["diagnostics"][0]["reused"] is True
    assert first["diagnostics"][0]["attempts"] == []
    assert second["diagnostics"][0]["reused"] is True
    provider.daily.assert_not_awaited()


async def test_context_reuses_an_immutable_bundle_across_sessions(
    reusable, study, settings, monkeypatch
):
    services, provider = reusable
    first = await services.workflow.prepare_context(now=MONDAY)
    path = settings.research.storage_path() / "current_context.json"
    contents = path.read_bytes()
    timestamp = path.stat().st_mtime_ns
    monkeypatch.setattr(
        "app.services.trend.build_snapshot",
        Mock(side_effect=AssertionError("unchanged context must not recompute indicators")),
    )
    engine = create_database_engine(settings)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            second = await create_services(
                session, settings, market_provider=provider
            ).workflow.prepare_context(now=MONDAY + timedelta(minutes=1))
    finally:
        await engine.dispose()
    assert first["context_version"] == second["context_version"]
    assert second["context_cache"]["reused"] is True
    assert path.read_bytes() == contents
    assert path.stat().st_mtime_ns == timestamp
    assert len(list((settings.research.storage_path() / "contexts").glob("*.json"))) == 1
    assert (await study.scalar(select(ResearchReport.id))) is None
    provider.daily.assert_not_awaited()


async def test_only_missing_symbol_is_fetched_and_next_preparation_reuses_it(reusable):
    services, provider = reusable
    payload = await import_payload(services)
    await services.targets.add(ResearchTargetInput(symbol="123456", name="合成缺口标的"))
    provider.daily.side_effect = None
    provider.daily.return_value = payload
    first = await services.workflow_data.sync(now=MONDAY)
    assert [row["reused"] for row in first["diagnostics"]] == [True, False]
    assert provider.daily.await_args.args[0] == "123456"
    await services.workflow_data.sync(now=MONDAY + timedelta(minutes=1))
    provider.daily.assert_awaited_once()


async def test_short_complete_history_is_waited_for_instead_of_refetched(reusable):
    services, provider = reusable
    payload = await import_payload(services, count=20)
    await services.targets.add(ResearchTargetInput(symbol="123456", name="合成短历史ETF"))
    provider.daily.side_effect = None
    provider.daily.return_value = payload
    await services.workflow_data.sync(now=MONDAY)
    row = await services.materials.for_symbol("123456", MONDAY)
    assert row["can_reuse"] is True
    assert row["analysis_ready"] is False
    assert row["needs_fetch"] is False
    await services.workflow_data.sync(now=MONDAY + timedelta(minutes=1))
    provider.daily.assert_awaited_once()
    next_session = await services.materials.for_symbol("123456", MONDAY.replace(hour=16))
    assert next_session["needs_fetch"] is True


async def test_force_refresh_replaces_the_whole_adjusted_vintage(reusable):
    services, provider = reusable
    before = await services.workflow.prepare_context(now=MONDAY)
    provider.daily.side_effect = None
    provider.daily.return_value = await import_payload(services, close="2")
    await services.workflow_data.sync(now=MONDAY, force=True)
    after = await services.workflow.prepare_context(now=MONDAY)
    assert before["context_version"] != after["context_version"]
    assert after["context_changes"]["updated_materials"] == ["515880"]
    bars = await services.market.bars_for("515880")
    assert {row["close"] for row in bars} == {"2"}
    assert {row["source"] for row in bars} == {"synthetic-refill-only"}


async def test_parallel_preparations_do_not_duplicate_a_missing_dataset(reusable, settings):
    services, provider = reusable
    payload = await import_payload(services)
    await services.targets.add(ResearchTargetInput(symbol="123456", name="合成并发补取标的"))
    entered, release = asyncio.Event(), asyncio.Event()

    async def collect(_symbol, _now):
        entered.set()
        await release.wait()
        return payload

    provider.daily.side_effect = collect
    engine = create_database_engine(settings)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as one, factory() as two:
            first = asyncio.create_task(
                create_services(one, settings, market_provider=provider).workflow_data.sync(
                    now=MONDAY, symbols=["123456"]
                )
            )
            await entered.wait()
            second = asyncio.create_task(
                create_services(two, settings, market_provider=provider).workflow_data.sync(
                    now=MONDAY, symbols=["123456"]
                )
            )
            release.set()
            results = await asyncio.gather(first, second)
    finally:
        await engine.dispose()
    provider.daily.assert_awaited_once()
    assert sorted(result["diagnostics"][0]["reused"] for result in results) == [False, True]


async def test_valid_midday_quote_is_reused_during_the_lunch_window(reusable):
    services, provider = reusable
    now = MONDAY.replace(hour=11, minute=40)
    provider.snapshot.side_effect = None
    provider.snapshot.return_value = {
        "symbol": "515880",
        "price": "1",
        "as_of": now.replace(minute=30).isoformat(),
        "fetched_at": now.isoformat(),
        "adjustment": "raw",
        "final_daily_bar": False,
        "source": "synthetic-midday-only",
        "timestamp_kind": "minute_bar_end",
    }
    await services.workflow_data.sync("midday", now=now)
    await services.workflow_data.sync("midday", now=now + timedelta(minutes=1))
    provider.snapshot.assert_awaited_once()
    provider.daily.assert_not_awaited()


@pytest.mark.parametrize(
    "changes",
    [
        {
            "intraday": {"source": "sina", "fallback_source": "none"},
        },
        {"intraday": {"fallback_source": "none"}},
        {"sources": {"sina": {"url_template": "https://synthetic.test/quotes/{symbol}"}}},
        {"sources": {"sina": {"referer": "https://synthetic.test/funds"}}},
    ],
)
async def test_changed_intraday_source_rejects_old_cache_without_refetching_daily(
    reusable, study, settings, changes
):
    services, provider = reusable
    now = MONDAY.replace(hour=11, minute=40)
    provider.snapshot.side_effect = None
    provider.snapshot.return_value = {
        "symbol": "515880",
        "price": "1",
        "as_of": now.replace(minute=30).isoformat(),
        "fetched_at": now.isoformat(),
        "adjustment": "raw",
        "final_daily_bar": False,
        "source": "synthetic-midday-only",
        "timestamp_kind": "provider_quote_time",
    }
    await services.workflow_data.sync("midday", now=now)
    await services.workflow_data.sync("midday", now=now)
    assert provider.snapshot.await_count == 1
    configuration = read_config(settings._source_file)
    for section, values in changes.items():
        if section == "sources":
            for source, connection in values.items():
                configuration["research"]["data"]["sources"][source].update(connection)
        else:
            configuration["research"]["data"][section].update(values)
    save_config(settings._source_file, configuration)
    changed = load_settings(settings._source_file)
    other = create_services(study, changed, market_provider=provider)
    await other.workflow_data.sync("midday", now=now)
    await other.workflow_data.sync("midday", now=now)
    assert provider.snapshot.await_count == 2
    provider.daily.assert_not_awaited()


async def test_manual_report_preserves_its_evidence_version(reusable, settings):
    services, provider = reusable
    result = await services.workflow.analyze_session(
        AnalysisInput(slot="premarket", request_id="synthetic-pinned-manual-report"), now=MONDAY
    )
    report = result["report"]
    pinned = services.workflow.context_bundle(report["context_version"])
    evidence_before = Path(pinned["market_evidence_file"]).read_bytes()
    await services.market.replace_bars(
        "515880", await import_payload(services, close="3"), now=MONDAY
    )
    assert services.workflow.context_bundle(report["context_version"]) == pinned
    assert Path(pinned["market_evidence_file"]).read_bytes() == evidence_before
    provider.daily.assert_not_awaited()


def test_legacy_preferences_remain_stored_but_are_not_research_inputs(ready):
    before = ready.get("/api/v1/workflow/context").json()
    assert (
        ready.put(
            "/api/v1/preferences",
            json={"horizon_months": 12, "monthly_min_fen": 12300, "monthly_max_fen": 45600},
        ).status_code
        == 200
    )
    after = ready.get("/api/v1/workflow/context").json()
    assert after["context_version"] == before["context_version"]
    assert "preferences" not in after
    assert "monthly_min_fen" not in json.dumps(after)
    assert ready.get("/api/v1/preferences").json()["horizon_months"] == 12
    archived = ready.get(f"/api/v1/workflow/context/versions/{after['context_version']}").json()
    assert {key: value for key, value in after.items() if key != "context_cache"} == archived


def test_version_backfill_preserves_existing_market_data(configured_settings):
    command.upgrade(migration_config(configured_settings), "0003")
    with closing(sqlite3.connect(configured_settings.database_path, autocommit=True)) as db:
        for adjustment in ("raw", "qfq"):
            db.execute(
                "INSERT INTO daily_bars "
                "(symbol, trade_date, adjustment, open, high, low, close, "
                "volume, source, fetched_at) "
                "VALUES (?, ?, ?, '1', '1', '1', '1', '100', ?, ?)",
                (
                    "123456",
                    "2026-01-02",
                    adjustment,
                    "synthetic-migration-only",
                    "2026-01-02T16:00:00+08:00",
                ),
            )
        previous = db.execute(
            "SELECT symbol, trade_date, adjustment, open, high, low, close, volume, source "
            "FROM daily_bars ORDER BY id"
        ).fetchall()
    upgrade_database(configured_settings)
    with closing(sqlite3.connect(configured_settings.database_path)) as db:
        assert (
            db.execute(
                "SELECT symbol, trade_date, adjustment, open, high, low, close, volume, source "
                "FROM daily_bars ORDER BY id"
            ).fetchall()
            == previous
        )
        assert db.execute("SELECT DISTINCT fetched_at FROM daily_bars").fetchall() == [
            ("2026-01-02 08:00:00.000000",)
        ]
        assert db.execute(
            "SELECT symbol, revision, request_fingerprint FROM market_versions"
        ).fetchall() == [("123456", 1, None)]


async def test_an_unresolved_gap_is_not_repeatedly_fetched_from_the_same_complete_batch(reusable):
    services, provider = reusable
    payload = await import_payload(services)
    missing = sorted({row.trade_date for row in payload.bars})[-10]
    payload = payload.model_copy(
        update={"bars": [row for row in payload.bars if row.trade_date != missing]}
    )
    await services.market.replace_bars("515880", payload, now=MONDAY)
    provider.daily.side_effect = None
    provider.daily.return_value = payload
    await services.workflow_data.sync(now=MONDAY)
    row = await services.materials.for_symbol("515880", MONDAY)
    assert row["needs_fetch"] is False
    assert row["analysis_ready"] is False
    await services.workflow_data.sync(now=MONDAY + timedelta(minutes=1))
    provider.daily.assert_awaited_once()
    report = await services.workflow.analyze_session(
        AnalysisInput(slot="premarket", request_id="synthetic-unresolved-gap"), now=MONDAY
    )
    assert report["report"]["status"] == "needs_data"
    assert report["report"]["trends"][0]["action"] == "await_data"


async def test_future_and_incomplete_bars_do_not_make_a_reusable_batch(reusable):
    services, _ = reusable
    payload = await import_payload(services)
    extra = [
        next(row for row in reversed(payload.bars) if row.adjustment == adjustment).model_copy(
            update={"trade_date": MONDAY.date()}
        )
        for adjustment in ("raw", "qfq")
    ]
    await services.market.replace_bars(
        "515880",
        payload.model_copy(update={"bars": [*payload.bars, *extra]}),
        now=MONDAY.replace(hour=16),
    )
    row = await services.materials.for_symbol("515880", MONDAY)
    assert row["needs_fetch"] is True
    assert row["analysis_ready"] is False
    report = await services.workflow.analyze_session(
        AnalysisInput(slot="premarket", request_id="synthetic-future-material"), now=MONDAY
    )
    assert report["report"]["status"] == "needs_data"


def test_context_inspection_does_not_fetch_or_create_reports(ready, settings):
    provider = AsyncMock(spec=MarketDataProvider)
    provider.daily.side_effect = AssertionError("inspection must not fetch")
    ready.app.dependency_overrides[get_market_provider] = lambda: provider
    try:
        first = ready.get("/api/v1/workflow/context").json()
        second = ready.get("/api/v1/workflow/context").json()
        assert first["context_version"] == second["context_version"]
        assert second["context_cache"]["reused"] is True
        assert ready.post("/api/v1/workflow/context/prepare").status_code == 200
        provider.daily.assert_not_awaited()
        with closing(sqlite3.connect(settings.database_path)) as db:
            assert db.execute("SELECT COUNT(*) FROM research_reports").fetchone() == (0,)
            assert db.execute("SELECT COUNT(*) FROM daily_bars").fetchone() == (0,)
        portable = ready.get(
            f"/api/v1/workflow/context/versions/{first['context_version']}/export"
        ).json()
        assert portable["context"]["context_hash"] == first["context_hash"]
        assert "daily_evidence" in portable["market_evidence"]
    finally:
        ready.app.dependency_overrides.clear()


@pytest.mark.parametrize("scenario", ["failed", "fetched", "reused"])
def test_web_material_diagnostic_matches_openapi(ready, monkeypatch, scenario: str) -> None:
    today = datetime.now(SHANGHAI).date()
    day = (today - timedelta(days=2)).isoformat()
    calendar = {
        "source": "synthetic-calendar",
        "coverage_start": day,
        "coverage_end": (today + timedelta(days=1)).isoformat(),
        "sessions": [day],
    }
    assert ready.put("/api/v1/calendar", json=calendar).status_code == 200
    provider = AsyncMock(spec=MarketDataProvider)
    if scenario == "failed":
        provider.daily.side_effect = CollectionError("synthetic temporary failure", retryable=True)
    else:
        provider.daily.return_value = MarketImport.model_validate(
            {
                "source": "synthetic-daily",
                "bars": [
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
                ],
            }
        )
    monkeypatch.setitem(ready.app.dependency_overrides, get_market_provider, lambda: provider)
    path = "/api/v1/workflow/materials/prepare"
    if scenario == "reused":
        assert ready.post(path, json={"symbol": "515880"}).status_code == 200
    result = ready.post(path, json={"symbol": "515880"})
    assert result.status_code == 200
    provider.daily.assert_awaited_once()
    body = result.json()
    inventory = body["inventory"]
    cached = ready.get("/api/v1/workflow/materials").json()
    for field in ("scope_revision", "collection_revisions"):
        assert cached[field] == inventory[field]
    assert set(cached["collection_revisions"]) == {item["symbol"] for item in cached["materials"]}
    (diagnostic,) = body["collection"]["diagnostics"]
    schema = ready.get("/openapi.json").json()["components"]["schemas"]["CollectionDiagnostic"]
    assert set(schema["required"]) <= diagnostic.keys()
    assert diagnostic["symbol"] == "515880"
    assert diagnostic["intraday_error"] is None
    assert diagnostic["cached_data_as_of"] is None
    assert len(diagnostic["attempts"]) == (0 if scenario == "reused" else 1)
    if scenario == "failed":
        assert diagnostic["status"] == "failed"
        assert diagnostic["data_as_of"] is None
        assert diagnostic["source"] is None
        assert diagnostic["reused"] is None
        assert body["inventory"]["status"] == "needs_data"
        again = ready.post(path, json={"symbol": "515880"}).json()["inventory"]
        assert again["scope_revision"] == inventory["scope_revision"]
        assert again["materials"] == inventory["materials"]
        assert (
            again["collection_revisions"]["515880"] != inventory["collection_revisions"]["515880"]
        )
        for symbol, version in inventory["collection_revisions"].items():
            if symbol != "515880":
                assert again["collection_revisions"][symbol] == version
    else:
        assert diagnostic["status"] == "success"
        assert diagnostic["data_as_of"] == day
        assert diagnostic["source"] == "synthetic-daily"
        assert diagnostic["reused"] is (scenario == "reused")


async def test_scope_changes_do_not_restore_an_old_context_delta(reusable):
    services, provider = reusable
    first = await services.workflow.prepare_context(now=MONDAY)
    await services.targets.add(ResearchTargetInput(symbol="123456", name="合成短暂观察"))
    await services.workflow.prepare_context(now=MONDAY)
    await services.targets.remove("123456")
    latest = await services.workflow.prepare_context(now=MONDAY)
    assert latest["context_version"] != first["context_version"]
    assert latest["context_changes"]["removed_targets"] == ["123456"]
    provider.daily.assert_not_awaited()


def test_notes_can_reference_a_context_without_creating_a_report(ready):
    context = ready.get("/api/v1/workflow/context").json()
    note = {
        "request_id": "synthetic-context-note",
        "body": "合成待核实问题",
        "context_version": context["context_version"],
    }
    assert ready.post("/api/v1/workflow/notes", json=note).status_code == 201
    after = ready.get("/api/v1/workflow/context").json()
    assert after["recent_notes"][0]["context_version"] == context["context_version"]
    assert ready.get("/api/v1/workflow/reports").json() == []
    assert (
        ready.post(
            "/api/v1/workflow/notes", json={**note, "context_version": after["context_version"]}
        ).status_code
        == 409
    )
    assert (
        ready.post(
            "/api/v1/workflow/notes",
            json={**note, "request_id": "synthetic-unknown-context", "context_version": "a" * 64},
        ).status_code
        == 409
    )


def test_web_timeout_cancels_the_attempt_and_releases_the_dataset_lock(ready, settings):
    cancelled = asyncio.Event()

    async def pending(_symbol, _now):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    provider = AsyncMock(spec=MarketDataProvider)
    provider.daily.side_effect = pending
    changed = settings.model_copy(update={"material_prepare_timeout_seconds": 0.45})
    ready.app.dependency_overrides[http_settings] = lambda: changed
    ready.app.dependency_overrides[get_market_provider] = lambda: provider
    try:
        failed = ready.post("/api/v1/workflow/materials/prepare", json={"symbol": "515880"})
        assert failed.status_code == 503
        assert failed.json()["code"] == "COLLECTION_TIMEOUT"
        assert cancelled.is_set()
        provider.daily.side_effect = CollectionError("synthetic immediate failure", retryable=False)
        retried = ready.post("/api/v1/workflow/materials/prepare", json={"symbol": "515880"})
        assert retried.status_code == 200
        assert provider.daily.await_count == 2
    finally:
        ready.app.dependency_overrides.clear()


async def test_changing_the_requested_history_range_invalidates_reuse(reusable, study, settings):
    services, provider = reusable
    provider.daily.side_effect = None
    provider.daily.return_value = await import_payload(services)
    await services.workflow_data.sync(now=MONDAY, force=True)
    new_data = settings.research.data.model_copy(
        update={
            "daily": settings.research.data.daily.model_copy(
                update={
                    "history_lookback_days": settings.research.data.daily.history_lookback_days + 1
                }
            )
        }
    )
    changed = settings.model_copy(
        update={"research": settings.research.model_copy(update={"data": new_data})}
    )
    other = create_services(study, changed, market_provider=provider)
    row = await other.materials.for_symbol("515880", MONDAY)
    assert row["needs_fetch"] is True
    assert row["analysis_ready"] is False


async def test_switching_daily_source_refetches_one_complete_batch_then_reuses(
    reusable, study, settings
):
    services, provider = reusable
    provider.daily.side_effect = None
    provider.daily.return_value = await import_payload(services)
    await services.workflow_data.sync(now=MONDAY, force=True)
    config = read_config(settings._source_file)
    config["research"]["data"]["daily"]["source"] = "eastmoney"
    save_config(settings._source_file, config)
    changed = load_settings(settings._source_file)
    other = create_services(study, changed, market_provider=provider)
    result = await other.workflow_data.sync(now=MONDAY)
    assert not result["errors"]
    assert result["diagnostics"][0]["reused"] is False
    assert provider.daily.await_count == 2
    repeated = await other.workflow_data.sync(now=MONDAY)
    assert repeated["diagnostics"][0]["reused"] is True
    assert provider.daily.await_count == 2
    provider.snapshot.assert_not_awaited()


async def test_success_record_failure_rolls_back_whole_daily_batch(reusable, study):
    services, provider = reusable
    before = await services.market.bars_for("515880")
    provider.daily.side_effect = None
    provider.daily.return_value = await import_payload(services, close="2")
    await study.execute(
        text(
            "CREATE TRIGGER synthetic_sync_failure BEFORE INSERT ON sync_runs "
            "WHEN NEW.status = 'success' BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END"
        )
    )
    await study.commit()
    with pytest.raises(CollectionError):
        await services.market.sync_symbol("515880", now=MONDAY)
    assert await services.market.bars_for("515880") == before
    records = await services.market.sync_runs(symbol="515880")
    assert [row["status"] for row in records] == ["failed"]
    assert "synthetic failure" not in records[0]["detail"]
    assert "INSERT" not in records[0]["detail"]


@pytest.mark.parametrize("change", ["market", "scope", "strategy"])
async def test_report_rechecks_source_inside_write_transaction(
    reusable, study, monkeypatch, change
):
    services, _ = reusable
    archive = services.workflow._archive
    lock = archive.configuration_lock

    @asynccontextmanager
    async def change_before_submit():
        async with lock():
            if change == "market":
                payload = await import_payload(services, close="3")
                await services.market.replace_bars("515880", payload, now=MONDAY)
            elif change == "scope":
                await services.targets.add(ResearchTargetInput(symbol="123456", name="合成变更"))
            else:
                from app.schemas.strategy import StrategyDocument

                current = await services.strategy.detail("default")
                document = StrategyDocument(
                    name=current.name,
                    description=current.description,
                    symbols=current.symbols,
                    markdown=current.markdown + "\n合成变更",
                )
                await services.strategy.change("default", current.generation, document=document)
            yield

    monkeypatch.setattr(archive, "configuration_lock", change_before_submit)
    with pytest.raises(StateConflict) as conflict:
        await services.workflow.analyze_session(
            AnalysisInput(slot="premarket", request_id="synthetic-check-before-write"),
            now=MONDAY,
        )
    assert conflict.value.code == "RESEARCH_STALE"
    assert await study.scalar(select(ResearchReport.id)) is None


def test_inventory_scope_revision_tracks_remove_and_restore(ready):
    path = "/api/v1/workflow/materials"
    before = ready.get(path).json()
    row = next(item for item in before["materials"] if item["symbol"] == "515880")
    assert ready.delete("/api/v1/research-targets/515880").is_success
    assert ready.post(
        "/api/v1/research-targets", json={"symbol": "515880", "name": row["name"]}
    ).is_success
    after = ready.get(path).json()
    assert after["scope_revision"] != before["scope_revision"]
    assert after["collection_revisions"] == before["collection_revisions"]


async def test_hithink_freezes_independent_receipts_and_rechecks_primary(
    reusable, settings, monkeypatch
) -> None:
    services, primary = reusable
    workflow = services.workflow
    settings.research.data.sources.hithink.enabled = True
    supplement = services.workflow_data.supplement
    provider = supplement.service.provider
    before = await workflow.prepare_context(now=MONDAY)
    day = MONDAY.date() - timedelta(days=3)
    recent = before["daily_evidence_summary"]["515880"]["qfq"]["recent_five"]
    rows = [
        BarInput.model_validate({key: row[key] for key in BarInput.model_fields}) for row in recent
    ]
    nav = AsyncMock(side_effect=DomainError("合成净值暂缺"))
    daily = AsyncMock(return_value=({row.trade_date: row for row in rows}, "d" * 64, MONDAY))
    monkeypatch.setattr(provider, "nav", nav)
    monkeypatch.setattr(provider, "daily", daily)
    result = await services.workflow_data.sync(now=MONDAY)
    assert result["errors"] == []
    assert result["diagnostics"][0]["hithink_errors"] == {"nav": "合成净值暂缺"}
    first = await workflow.prepare_context(now=MONDAY)
    item = first["hithink"]["515880"]
    assert item["nav"] is None
    assert item["comparison"]["compared_prices"] == 20
    assert item["comparison"]["missing_hithink"]
    assert not item["comparison"]["prices_match"]
    assert first["context_version"] != before["context_version"]
    assert first["market_evidence_file"] == before["market_evidence_file"]
    assert any("合成净值暂缺" in gap["reason"] for gap in first["data_gaps"])
    nav.side_effect = None
    value = NetValue(nav_date=int(MONDAY.timestamp() * 1000), unit_nav="1.2", adj_nav=None)
    nav.return_value = (value, day, "a" * 64, MONDAY)
    await services.workflow_data.sync(now=MONDAY)
    second = await workflow.prepare_context(now=MONDAY)
    assert second["context_version"] != first["context_version"]
    assert second["hithink"]["515880"]["nav"]["nav_date"] == day.isoformat()
    assert workflow.context_bundle(first["context_version"])["hithink"]["515880"] == item
    await services.workflow_data.sync(now=MONDAY + timedelta(minutes=5))
    assert (await workflow.prepare_context(now=MONDAY))["context_cache"]["reused"]
    assert nav.await_count == 2
    daily.assert_awaited_once()
    primary.daily.assert_not_awaited()
    assert not (await workflow.prepare_context(now=MONDAY - timedelta(minutes=1)))["hithink"]
    settings.research.data.sources.hithink.enabled = False
    assert (await workflow.prepare_context(now=MONDAY))["context_version"] == before[
        "context_version"
    ]


async def test_hithink_recompares_cached_sample_and_flags_failed_refresh(
    reusable, settings, monkeypatch
) -> None:
    services, primary = reusable
    settings.research.data.sources.hithink.enabled = True
    provider = services.workflow_data.supplement.service.provider
    current = await import_payload(services)
    sample = {
        row.trade_date: row
        for row in current.bars
        if row.adjustment == "qfq" and row.trade_date >= MONDAY.date() - timedelta(days=14)
    }
    nav = AsyncMock(side_effect=DomainError("合成净值缺失"))
    daily = AsyncMock(return_value=(sample, "d" * 64, MONDAY))
    monkeypatch.setattr(provider, "nav", nav)
    monkeypatch.setattr(provider, "daily", daily)
    await services.workflow_data.sync(now=MONDAY)
    initial = await services.workflow.prepare_context(now=MONDAY)
    assert initial["hithink"]["515880"]["comparison"]["prices_match"]
    changed = await import_payload(services, close="2")
    await services.market.replace_bars("515880", changed, now=MONDAY)
    refreshed = await services.workflow.prepare_context(now=MONDAY)
    check = refreshed["hithink"]["515880"]["comparison"]
    assert not check["prices_match"]
    assert len(check["price_differences"]) == 4 * len(sample)
    assert refreshed["context_changes"]["updated_hithink"] == ["515880"]
    daily.assert_awaited_once()
    primary.daily.side_effect = None
    primary.daily.return_value = changed
    daily.side_effect = DomainError("合成补取失败")
    await services.workflow_data.sync(now=MONDAY, force=True)
    failed = await services.workflow.prepare_context(now=MONDAY)
    saved = failed["hithink"]["515880"]
    assert saved["errors"]["daily"] == "合成补取失败"
    assert saved["daily"] == initial["hithink"]["515880"]["daily"]
    assert saved["comparison"] == check
    cache = settings.research.storage_path() / "hithink" / "2026-10-25" / "515880.json"
    cache.write_text("{}")
    damaged = await services.workflow.prepare_context(now=MONDAY)
    assert "cache" in damaged["hithink"]["515880"]["errors"]
    assert "comparison" not in damaged["hithink"]["515880"]


async def test_hithink_cancelled_daily_preserves_completed_nav(
    reusable, settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    services, _ = reusable
    settings.research.data.sources.hithink.enabled = True
    supplement = services.workflow_data.supplement
    provider = supplement.service.provider
    day = MONDAY.date() - timedelta(days=3)
    value = NetValue(nav_date=1792684800000, unit_nav="1.2", adj_nav=None)
    nav = AsyncMock(return_value=(value, day, "a" * 64, MONDAY))
    monkeypatch.setattr(provider, "nav", nav)
    monkeypatch.setattr(provider, "daily", AsyncMock(side_effect=asyncio.CancelledError))
    with pytest.raises(asyncio.CancelledError):
        await services.workflow_data.sync(now=MONDAY)
    saved = supplement.read("515880", MONDAY)
    assert saved is not None and saved.nav is not None
    assert saved.nav.nav_date == day
    assert saved.daily is None and "daily" in saved.errors


@pytest.mark.parametrize("force", [False, True])
async def test_hithink_waiter_keeps_fresh_receipts(
    reusable: tuple[Services, AsyncMock],
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    force: bool,
) -> None:
    services, primary = reusable
    if force:
        primary.daily.side_effect = None
        primary.daily.return_value = await import_payload(services)
    settings.research.data.sources.hithink.enabled = True
    supplement = services.workflow_data.supplement
    calendar = await services.market.calendar()
    assert calendar is not None
    clock = Mock()
    clock.now.return_value = MONDAY
    monkeypatch.setattr("app.services.workflow_data.datetime", clock)
    monkeypatch.setattr("app.services.research_supplement.datetime", clock)
    fetched = MONDAY + timedelta(seconds=2)
    day = MONDAY.date() - timedelta(days=3)
    value = NetValue(nav_date=1792684800000, unit_nav="1.2", adj_nav=None)
    bar = BarInput.model_validate(
        dict(trade_date=day, adjustment="qfq", open=1, high=2, low=1, close=2, volume=10)
    )
    first_started = asyncio.Event()
    second_waiting = asyncio.Event()
    lock = supplement.archive.data_lock

    @asynccontextmanager
    async def observed_lock(kind: str, symbol: str) -> AsyncIterator[None]:
        if kind == "hithink" and first_started.is_set():
            second_waiting.set()
        async with lock(kind, symbol):
            yield

    async def get_nav(code: str) -> tuple[NetValue, date, str, datetime]:
        assert code == "515880.SH"
        if first_started.is_set():
            raise DomainError("净值失败")
        first_started.set()
        await second_waiting.wait()
        clock.now.return_value = fetched
        return value, day, "a" * 64, fetched

    nav = AsyncMock(side_effect=get_nav)
    daily = AsyncMock(side_effect=[({day: bar}, "d" * 64, fetched), DomainError("日线失败")])
    monkeypatch.setattr(supplement.archive, "data_lock", observed_lock)
    monkeypatch.setattr(supplement.service.provider, "nav", nav)
    monkeypatch.setattr(supplement.service.provider, "daily", daily)
    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        first = group.create_task(
            supplement.refresh("515880", MONDAY, force=False, calendar=calendar)
        )
        await first_started.wait()
        clock.now.return_value = MONDAY + timedelta(seconds=1)
        second = group.create_task(services.workflow_data.sync(force=force))
    assert first.result() == {}
    saved = supplement.read("515880", fetched)
    assert saved and saved.nav and saved.daily
    assert saved.nav.nav_date == day and saved.daily.bars == [bar]
    assert nav.await_count == daily.await_count == (2 if force else 1)
    assert second.result()["diagnostics"][0]["hithink_errors"] == (
        {"nav": "净值失败", "daily": "日线失败"} if force else {}
    )
    assert supplement.read("515880", MONDAY) is None
    # 显式旧时点即使强制补取，也不能用旧视图覆盖同一截止日的较新缓存。
    errors = await supplement.refresh("515880", MONDAY, force=True, calendar=calendar)
    assert "cache" in errors
    assert supplement.read("515880", fetched) == saved
    assert nav.await_count == daily.await_count == (2 if force else 1)


async def test_hithink_wait_crossing_daily_cutoff(
    reusable: tuple[Services, AsyncMock], settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    services, _ = reusable
    settings.research.data.sources.hithink.enabled = True
    supplement = services.workflow_data.supplement
    clock = Mock()
    clock.now.return_value = MONDAY.replace(hour=15, minute=14, second=59)
    monkeypatch.setattr("app.services.workflow_data.datetime", clock)
    monkeypatch.setattr("app.services.research_supplement.datetime", clock)
    lock = supplement.archive.data_lock
    after = MONDAY.replace(hour=15, minute=15)

    @asynccontextmanager
    async def crossing_lock(kind: str, symbol: str) -> AsyncIterator[None]:
        async with lock(kind, symbol):
            if kind == "hithink":
                clock.now.return_value = after
            yield

    monkeypatch.setattr(supplement.archive, "data_lock", crossing_lock)
    provider = supplement.service.provider
    value = NetValue(nav_date=int(after.timestamp() * 1000), unit_nav="1.2", adj_nav=None)
    monkeypatch.setattr(
        provider, "nav", AsyncMock(return_value=(value, after.date(), "a" * 64, after))
    )
    daily = AsyncMock(side_effect=DomainError("日线失败"))
    monkeypatch.setattr(provider, "daily", daily)
    await services.workflow_data.sync()
    daily.assert_awaited_once_with("515880.SH", after.date() - timedelta(days=13), after.date())
    saved = supplement.read("515880", after)
    assert saved and saved.nav and saved.nav.nav_date == after.date()
    assert supplement.read("515880", MONDAY) is None
