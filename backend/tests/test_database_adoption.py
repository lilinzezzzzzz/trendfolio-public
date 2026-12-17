"""统一数据库模型的真实 SQLite 回归；所有记录均为合成数据。"""

import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from uuid import UUID

import pytest
from alembic import command
from sqlalchemy import DateTime, Uuid, select

from app.clock import database_time
from app.dao.portfolio import PortfolioDao
from app.dao.research import ResearchDao
from app.dao.research_targets import ResearchTargetDao
from app.infrastructure.database import create_database_engine
from app.models import Base, LedgerEntry, ResearchReport, ResearchTarget
from app.schemas.portfolio import EntryInput
from app.schemas.workflow import NoteInput
from app.utils.database import ModelMixin, new_async_session_maker, write_transaction
from migrations.operations import migration_config, migration_heads, upgrade_database

SOURCE_TIME = "2026-11-12T10:20:30.123456+08:00"
AGENT_METADATA_TABLES = {
    "agent_tasks",
    "agent_task_events",
    "agent_session_bindings",
    "agent_execution_slots",
}


def test_every_business_model_uses_uuid_and_utc_audit_columns():
    for table in Base.metadata.tables.values():
        assert not table.foreign_keys
        if table.name in AGENT_METADATA_TABLES:
            continue
        assert isinstance(table.c.id.type, Uuid), table.name
        assert table.c.creator_type.nullable is False
        for field in ["created_at", "updated_at", "deleted_at"]:
            assert isinstance(table.c[field].type, DateTime)
            assert table.c[field].type.timezone is False
    assert issubclass(LedgerEntry, ModelMixin)
    assert LedgerEntry.has_deleted_at_column() is False
    assert ResearchReport.has_deleted_at_column() is False
    assert ResearchTarget.has_deleted_at_column() is True


def test_uuid_migration_preserves_values_sequences_and_logical_references(
    configured_settings, baseline
):
    config = migration_config(configured_settings)
    command.upgrade(config, "0004")
    with closing(sqlite3.connect(configured_settings.database_path, autocommit=True)) as db:
        db.execute("INSERT INTO baseline VALUES (1, ?, ?)", (json.dumps(baseline), SOURCE_TIME))
        for identity in [3, 9]:
            db.execute(
                "INSERT INTO ledger_entries VALUES (?, ?, ?, 'deposit', NULL, 0, '0', 0, ?, ?, ?)",
                (
                    identity,
                    f"synthetic-ledger-{identity}",
                    SOURCE_TIME,
                    identity * 100,
                    "synthetic-ledger-note",
                    SOURCE_TIME,
                ),
            )
        db.execute(
            "INSERT INTO holdings_snapshots VALUES (5, 'synthetic-snapshot', ?, 9, ?)",
            (json.dumps({"source": "synthetic-snapshot-only"}), SOURCE_TIME),
        )
        payloads = [
            {"kind": "session_analysis", "status": "ready", "request_id": "synthetic-report"},
            {"kind": "agent_note", "category": "plan", "request_id": "synthetic-plan"},
            {
                "kind": "agent_note",
                "category": "review",
                "request_id": "synthetic-review",
                "resolves_note_id": 2,
                "based_on_report_id": 1,
                "changes": [{"previous_report_id": 1}],
                "holdings_snapshot_id": 5,
                "executed_ids": [3, 9],
                "ledger": [{"id": 9}],
                "body": "正文里的数字 1 和 2 保持原样",
            },
        ]
        for identity, payload in enumerate(payloads, 1):
            db.execute(
                "INSERT INTO research_reports VALUES (?, ?, ?)",
                (identity, SOURCE_TIME, json.dumps(payload, ensure_ascii=False)),
            )
        for active in [True, False]:
            db.execute(
                "INSERT INTO research_targets VALUES (?, ?, ?, ?, 7, ?, ?)",
                (
                    int(active) + 1,
                    "123456" if active else "654321",
                    "synthetic-target",
                    active,
                    SOURCE_TIME,
                    SOURCE_TIME,
                ),
            )
        db.execute(
            "INSERT INTO daily_bars VALUES (1, '123456', '2026-11-12', 'qfq', "
            "'1.01', '1.02', '1.00', '1.01', '100', 'synthetic-source', ?)",
            (SOURCE_TIME,),
        )
        db.execute("INSERT INTO market_versions VALUES ('123456', 8, ?, NULL)", (SOURCE_TIME,))
    upgrade_database(configured_settings)
    upgrade_database(configured_settings)
    with closing(sqlite3.connect(configured_settings.database_path)) as db:
        ledger = db.execute(
            "SELECT id, sequence, amount_fen, occurred_at FROM ledger_entries ORDER BY sequence"
        ).fetchall()
        assert [row[1:3] for row in ledger] == [(3, 300), (9, 900)]
        assert all(UUID(hex=row[0]).version == 7 for row in ledger)
        assert all(row[3] == "2026-11-12 02:20:30.123456" for row in ledger)
        snapshot = db.execute(
            "SELECT id, covered_ledger_sequence FROM holdings_snapshots"
        ).fetchone()
        assert snapshot[1] == 9
        reports = {
            json.loads(payload)["request_id"]: (identity, json.loads(payload))
            for identity, payload in db.execute("SELECT id, payload FROM research_reports")
        }
        review = reports["synthetic-review"][1]
        assert review["resolves_note_id"] == str(UUID(hex=reports["synthetic-plan"][0]))
        assert review["based_on_report_id"] == str(UUID(hex=reports["synthetic-report"][0]))
        assert review["changes"][0]["previous_report_id"] == review["based_on_report_id"]
        assert review["executed_ids"] == [str(UUID(hex=row[0])) for row in ledger]
        assert review["ledger"][0]["id"] == review["executed_ids"][1]
        assert review["holdings_snapshot_id"] == str(UUID(hex=snapshot[0]))
        assert review["body"] == "正文里的数字 1 和 2 保持原样"
        assert json.loads(db.execute("SELECT payload FROM baseline").fetchone()[0]) == baseline
        assert db.execute("SELECT json_type(payload) FROM baseline").fetchone() == ("object",)
        assert db.execute(
            "SELECT symbol, deleted_at IS NULL, revision FROM research_targets ORDER BY symbol"
        ).fetchall() == [("123456", 1, 7), ("654321", 0, 7)]
        assert db.execute("SELECT close, fetched_at FROM daily_bars").fetchone() == (
            "1.01",
            "2026-11-12 02:20:30.123456",
        )
        for table in Base.metadata.tables:
            if table in AGENT_METADATA_TABLES:
                assert db.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone() == (0,)
                continue
            assert db.execute(
                f'SELECT COUNT(*) FROM "{table}" WHERE creator_type != '
                "'system' OR creator_id IS NOT NULL OR updater_id IS NOT NULL"
            ).fetchone() == (0,)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        revisions = {row[0] for row in db.execute("SELECT version_num FROM alembic_version")}
        assert revisions == migration_heads()
    with pytest.raises(RuntimeError, match="irreversible"):
        command.downgrade(config, "0004")


@pytest.mark.parametrize("problem", ["timestamp", "reference"])
def test_failed_migration_rolls_back_schema_and_records(configured_settings, problem):
    config = migration_config(configured_settings)
    command.upgrade(config, "0004")
    payload = {"kind": "agent_note", "request_id": "synthetic-invalid-migration"}
    if problem == "reference":
        payload["resolves_note_id"] = 999
    source_time = "invalid-synthetic-timestamp" if problem == "timestamp" else SOURCE_TIME
    encoded = json.dumps(payload)
    with closing(sqlite3.connect(configured_settings.database_path, autocommit=True)) as db:
        db.execute("INSERT INTO research_reports VALUES (1, ?, ?)", (source_time, encoded))
    with pytest.raises(ValueError):
        upgrade_database(configured_settings)
    with closing(sqlite3.connect(configured_settings.database_path)) as db:
        assert db.execute("SELECT * FROM research_reports").fetchone() == (1, source_time, encoded)
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("0004",)
        assert (
            db.execute("SELECT name FROM sqlite_master WHERE name LIKE '_uuid_%'").fetchall() == []
        )
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


async def test_concurrent_ledger_sequence_allocation_is_independent_of_uuid(settings):
    settings.sqlite_timeout_seconds = 2
    engine = create_database_engine(settings)
    factory = new_async_session_maker(engine)

    async def append(index):
        async with factory() as session:
            dao = PortfolioDao(session)
            async with write_transaction(dao.session):
                row = await dao.new_entry(
                    EntryInput(
                        request_id=f"synthetic-concurrent-ledger-{index}",
                        occurred_at=datetime.fromisoformat(SOURCE_TIME),
                        kind="deposit",
                        amount_fen=100,
                    ),
                    SOURCE_TIME,
                )
                await dao.insert_entry(row)
            return row.id, row.sequence

    try:
        rows = await asyncio.gather(*(append(index) for index in range(8)))
        assert sorted(sequence for _identity, sequence in rows) == list(range(1, 9))
        assert len({identity for identity, _sequence in rows}) == 8
        assert all(identity.version == 7 for identity, _sequence in rows)
        async with factory() as session:
            stored = list(await session.scalars(select(LedgerEntry).order_by(LedgerEntry.sequence)))
            assert [row.sequence for row in stored] == list(range(1, 9))
            assert all(row.creator_type == "system" and row.creator_id is None for row in stored)
    finally:
        await engine.dispose()


async def test_application_audit_updates_and_rollbacks_have_no_user_identity(study, settings):
    from app.composition import create_services

    services = create_services(study, settings)
    await services.targets.remove("515880")
    row = await study.scalar(select(ResearchTarget).where(ResearchTarget.symbol == "515880"))
    assert row is not None and row.deleted_at is not None
    assert row.creator_type == "system" and row.creator_id is None
    assert row.updater_type == "system" and row.updater_id is None
    original_name = row.name
    await study.rollback()
    with pytest.raises(RuntimeError, match="synthetic rollback"):
        async with write_transaction(study):
            current = await study.scalar(
                select(ResearchTarget).where(ResearchTarget.symbol == "515880")
            )
            await ResearchTargetDao(study).restore_target(current, "must-roll-back")
            raise RuntimeError("synthetic rollback")
    reloaded = await study.scalar(select(ResearchTarget).where(ResearchTarget.symbol == "515880"))
    assert reloaded.name == original_name
    assert not hasattr(reloaded, "user_id")


async def test_record_revision_detects_insert_even_when_uuid_order_does_not_advance(
    study, settings
):
    from app.composition import create_services
    from app.dao.context import ContextDao

    services = create_services(study, settings)
    first = await services.workflow.add_note(
        NoteInput(request_id="synthetic-revision-first", body="synthetic-note")
    )
    dao = ResearchDao(study)
    before = await ContextDao(study).source_revision()
    async with write_transaction(dao.session):
        row = ResearchReport.create(
            id=UUID("00000000-0000-7000-8000-000000000001"),
            created_at=database_time(SOURCE_TIME),
            payload={"kind": "agent_note", "request_id": "synthetic-out-of-order-uuid"},
        )
        study.add(row)
    after = await ContextDao(study).source_revision()
    assert before["research"]["latest_id"] == after["research"]["latest_id"] == first["note"]["id"]
    assert after["research"]["count"] == before["research"]["count"] + 1


def test_append_only_models_reject_generic_update_and_no_integer_api_alias(client):
    from app.utils.database import BaseDao

    identity = UUID("00000000-0000-7000-8000-000000000001")
    with pytest.raises(ValueError, match="append-only"):
        BaseDao(model_cls=LedgerEntry).update_stmt(
            LedgerEntry.id == identity,
            values={"amount_fen": 123},
        )
    assert client.get("/api/v1/reports/1").status_code == 422
    assert (
        client.post(
            "/api/v1/workflow/notes",
            json={
                "request_id": "synthetic-invalid-integer-id",
                "body": "synthetic",
                "based_on_report_id": 1,
            },
        ).status_code
        == 422
    )


def test_legacy_submission_migration_preserves_existing_unknown_slot(configured_settings):
    config = migration_config(configured_settings)
    command.upgrade(config, "0008")
    conversation = "11111111111141118111111111111111"
    project = "/synthetic/project"
    with closing(sqlite3.connect(configured_settings.database_path, autocommit=True)) as db:
        db.execute(
            "INSERT INTO agent_execution_slots (project, harness, scope_id, "
            "conversation_id, may_have_sent) VALUES (?, 'codex', ?, ?, 1)",
            (project, "a" * 64, conversation),
        )
    command.upgrade(config, "0009")
    with closing(sqlite3.connect(configured_settings.database_path, autocommit=True)) as db:
        assert db.execute(
            "SELECT conversation_id, may_have_sent, turn_id, legacy_submission_id "
            "FROM agent_execution_slots WHERE project = ?",
            (project,),
        ).fetchone() == (conversation, 1, None, None)
        db.execute(
            "UPDATE agent_execution_slots SET legacy_submission_id = ? WHERE project = ?",
            ("22222222222242228222222222222222", project),
        )
    with pytest.raises(RuntimeError, match="still holds an execution slot"):
        command.downgrade(config, "0008")
