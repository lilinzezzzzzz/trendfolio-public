"""Verify frozen ETF research through the task and note APIs using synthetic inputs."""

import asyncio
import fcntl
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.config import SHANGHAI, Settings
from app.dao.research import ResearchDao
from app.errors import DependencyUnavailable, DomainError
from app.infrastructure.agents.protocol import AgentTurnResult
from app.infrastructure.files import FileStorage
from app.providers.hithink import HithinkProvider, NetValue
from app.services import agent_tasks, target_research, workflow
from tests.test_agent_tasks import SCOPE, SyntheticCodex, runtime, snapshot, subscription

SYMBOL = "515880"
OTHER = "588170"
ROOT = f"/api/v1/market/{SYMBOL}/agent-research"
WORKFLOW = "/api/v1/workflow"
AS_OF = datetime(2026, 6, 8, 10, tzinfo=SHANGHAI)


class ControlledClock(datetime):
    current = AS_OF

    @classmethod
    def now(cls, tz=None):
        return cls.current.astimezone(tz) if tz else cls.current.replace(tzinfo=None)


class ResearchCodex(SyntheticCodex):
    reply = ""

    async def observe(self, turn_id, publish):
        await super().observe(turn_id, publish)
        return AgentTurnResult(self.stop_status, self.reply)


@pytest.fixture(autouse=True)
def control_clock(monkeypatch):
    monkeypatch.setattr(ControlledClock, "current", AS_OF)
    monkeypatch.setattr(agent_tasks, "datetime", ControlledClock)
    monkeypatch.setattr(workflow, "datetime", ControlledClock)
    monkeypatch.setattr(target_research, "datetime", ControlledClock)
    monkeypatch.setattr("app.services.market.datetime", ControlledClock)
    monkeypatch.setattr("app.services.trend.datetime", ControlledClock)
    monkeypatch.setattr("app.services.market.now_iso", lambda: ControlledClock.current.isoformat())


def days_between(start, end):
    count = (end - start).days
    return [
        day.isoformat()
        for offset in range(count + 1)
        if (day := start + timedelta(days=offset)).weekday() < 5
    ]


async def seed(
    client,
    baseline,
    *,
    end=date(2026, 6, 30),
    last_bar=date(2026, 6, 5),
    close="1.00",
    calendar=True,
):
    first = date(2025, 10, 1)
    if calendar:
        saved = await client.put(
            "/api/v1/calendar",
            json={
                "source": "synthetic-calendar-only",
                "coverage_start": first.isoformat(),
                "coverage_end": end.isoformat(),
                "sessions": days_between(first, end),
            },
        )
        assert saved.status_code == 200, saved.text
    as_of = "2026-01-01"
    if baseline is not None:
        initialized = await client.post(
            "/api/v1/portfolio/initialize",
            json={**baseline, "source": "synthetic-account-isolation-marker", "as_of_date": as_of},
        )
        assert initialized.status_code == 201, initialized.text
    elif (
        await client.post("/api/v1/research-targets", json={"symbol": SYMBOL, "name": "合成 ETF"})
    ).status_code not in (200, 201):
        pytest.fail("synthetic target could not be initialized")
    sample = {
        "source": "synthetic-qfq-source-only",
        "bars": [
            {
                "trade_date": day,
                "adjustment": adjustment,
                "open": close,
                "close": close,
                "high": close,
                "low": close,
                "volume": "200",
            }
            for day in days_between(first, last_bar)
            for adjustment in ("raw", "qfq")
        ],
    }
    result = await client.post(f"/api/v1/market/{SYMBOL}/import", json=sample)
    assert result.status_code == 200, result.text


async def prepare(client):
    response = await client.post(f"{ROOT}/prepare")
    assert response.status_code == 200, response.text
    return response.json()


def submission(evidence):
    return {
        "context_version": evidence["context_version"],
        "client_request_id": str(uuid4()),
        "task_scope_id": SCOPE,
    }


def forecast(evidence):
    scenario = {
        "direction": "flat",
        "condition": "合成条件",
        "outlook": "合成情景",
        "invalidation": "若收盘突破合成区间则失效",
        "supporting_evidence": [{"ref": "indicators", "observation": "合成均线支撑"}],
        "opposing_evidence": [{"ref": "qfq:2026-06-05", "observation": "合成收盘反证"}],
    }
    return {
        "schema_version": "etf-forecast-1",
        "symbol": SYMBOL,
        "start_session": evidence["forecast_sessions"][0],
        "end_session": evidence["forecast_sessions"][-1],
        "verification": "到期按合成基准价复核收盘",
        "scenarios": {
            "baseline": scenario,
            "improvement": {**scenario, "direction": "up"},
            "deterioration": {**scenario, "direction": "down"},
        },
    }


async def complete_research(client, codex):
    evidence = await prepare(client)
    codex.reply = json.dumps(forecast(evidence), ensure_ascii=False)
    codex.complete.set()
    posted = await client.post(f"{ROOT}/tasks", json=submission(evidence))
    assert posted.status_code == 202, posted.text
    task_id = posted.json()["task_id"]
    await snapshot(client, task_id, "succeeded")
    return task_id, evidence


@pytest.mark.anyio
async def test_confirm_reconnect_validate_archive_and_rollback(settings, baseline, monkeypatch):
    codex = ResearchCodex()
    async with runtime(settings, codex, target_research_enabled=True) as (app, client):
        await seed(client, baseline)
        initial = await client.get(f"{WORKFLOW}/context")
        assert initial.status_code == 200, initial.text
        private_marker = "synthetic-private-note-body"
        note = await client.post(
            f"{WORKFLOW}/notes",
            json={"request_id": "synthetic-private-note", "body": private_marker},
        )
        assert note.status_code == 201, note.text
        directory = settings.research.storage_path()
        private_note_id = note.json()["note"]["id"]
        private_note_path = directory / "notes" / f"{private_note_id}.json"
        private_note_path.unlink()

        original_rows = ResearchDao.rows

        async def reject_notes(self, kind, *args):
            assert kind != "agent_note", "research task read private note bodies"
            return await original_rows(self, kind, *args)

        async def reject_note_exports(self, _ids):
            raise AssertionError("research task loaded unrelated note bodies for export")

        with monkeypatch.context() as guarded:
            guarded.setattr(ResearchDao, "rows", reject_notes)
            guarded.setattr(ResearchDao, "by_ids", reject_note_exports)
            evidence = await prepare(client)
            assert codex.starts == []
            assert len(evidence["qfq"]) == 120
            assert evidence["qfq"][-1]["trade_date"] == "2026-06-05"
            assert evidence["evidence_cutoff"] == "2026-06-05T15:00:00+08:00"
            assert [g["blocking"] for g in evidence["gaps"]] == [False, False, False]
            assert evidence["forecast_sessions"] == days_between(AS_OF.date(), date(2026, 6, 12))
            entry = (await client.get(f"/api/v1/market/{SYMBOL}/research")).json()
            assert entry["agent_target_research_enabled"] is True

            request = submission(evidence)
            accepted = await client.post(f"{ROOT}/tasks", json=request)
            assert accepted.status_code == 202, accepted.text
            task_id = accepted.json()["task_id"]
            duplicate = await client.post(f"{ROOT}/tasks", json=request)
            assert duplicate.status_code == 200 and duplicate.json()["task_id"] == task_id
            conflict = await client.post(
                f"{ROOT}/tasks", json={**request, "context_version": "f" * 64}
            )
            assert conflict.status_code == 409
            attempt, events = subscription(app, task_id, disconnect_at_seq=1)
            async with asyncio.timeout(3):
                await codex.start_entered.wait()
                await attempt
            assert [event["seq"] for event in events] == [1]
            message, correlation_id = codex.starts[0]
            assert correlation_id == task_id
            assert json.loads(message.split("冻结证据 JSON\n", 1)[1]) == evidence
            for forbidden in (
                OTHER,
                "cash_fen",
                "total_cost_fen",
                "synthetic-account",
                private_marker,
            ):
                assert forbidden not in message
            assert not (await client.post(f"{ROOT}/tasks/{task_id}/archive")).is_success

            codex.reply = json.dumps(forecast(evidence), ensure_ascii=False)
            codex.complete.set()
            replay, events = subscription(app, task_id, after_seq=1)
            async with asyncio.timeout(3):
                await replay
            assert [frame["seq"] for frame in events] == [2, 3, 4]
            assert events[-1]["task"]["status"] == "succeeded"
            assert events[-1]["task"]["conversation_id"] == codex.session_id
            assert codex.resumes == [None]
            assert len(codex.starts) == 1

            result = await client.get(f"{ROOT}/tasks/{task_id}/result")
            assert result.json()["forecast"] == forecast(evidence)
            assert result.json()["archived_note_id"] is None
            other = ROOT.replace(SYMBOL, OTHER)
            assert (await client.get(f"{other}/tasks/{task_id}/result")).status_code == 404

            original_insert = ResearchDao.insert

            async def broken_archive(*_args, **_kwargs):
                raise DependencyUnavailable("SYNTHETIC_ARCHIVE_FAILURE", "合成留档失败")

            guarded.setattr(ResearchDao, "insert", broken_archive)
            archive_url = f"{ROOT}/tasks/{task_id}/archive"
            assert (await client.post(archive_url)).status_code == 503
            assert (await client.get(f"{ROOT}/tasks/{task_id}/result")).json()[
                "archived_note_id"
            ] is None
            guarded.setattr(ResearchDao, "insert", original_insert)
            receipt = (await client.post(archive_url)).json()
            assert receipt["created"]
            assert receipt["context_version"] == evidence["context_version"]
            assert receipt["evidence_version"] == evidence["evidence_version"]
            path = settings.research.storage_path() / "notes" / f"{receipt['note_id']}.json"
            assert json.loads(path.read_text())["context_version"] == evidence["context_version"]
            duplicate_archive = (await client.post(archive_url)).json()
            assert duplicate_archive == {**receipt, "created": False}
            rolling = json.loads((directory / "current_context.json").read_text())
            assert {receipt["note_id"], private_note_id} <= {
                reference["id"] for reference in rolling["recent_notes"]
            }
            assert not private_note_path.exists()

        explicit_context = await client.get(f"{WORKFLOW}/context")
        assert explicit_context.status_code == 200, explicit_context.text
        assert explicit_context.json()["context_cache"]["reused"]
        assert json.loads(private_note_path.read_text())["body"] == private_marker

    # Simulate restarting with research submissions off and the same isolated archive.
    no_send = ResearchCodex()
    async with runtime(settings, no_send) as (_, client):
        current = (await client.get(f"{WORKFLOW}/context")).json()
        assert current["selected_symbols"] is None
        record = next(row for row in current["recent_notes"] if row["id"] == receipt["note_id"])
        assert record["context_version"] == evidence["context_version"]
        body = json.loads(Path(record["note_file"]).read_text())["body"]
        assert evidence["evidence_version"] in body
        assert evidence["framework_revision"] in body
        assert json.loads(body.split("\n\n", 1)[1]) == forecast(evidence)

        forecast_url = f"/api/v1/market/{SYMBOL}/forecast"
        current_market = (await client.get(f"/api/v1/market/{SYMBOL}/research")).json()
        assert current_market["agent_target_research_enabled"] is False
        assert current_market["trend"]["is_current_verified"]
        local = await client.get(
            forecast_url, params={"expected_revision": current_market["revision"]}
        )
        assert local.json()["status"] == "ready", local.text
        assert (await client.post(f"{ROOT}/tasks", json=submission(evidence))).json()["code"] == (
            "TARGET_RESEARCH_DISABLED"
        )
        assert (await client.get(f"{ROOT}/tasks/{task_id}/result")).json()["archived_note_id"] == (
            receipt["note_id"]
        )
        exported = await client.get(
            f"{WORKFLOW}/context/versions/{evidence['context_version']}/export"
        )
        assert exported.json()["market_evidence"]["daily_evidence"] == {
            SYMBOL: {"qfq": evidence["qfq"]}
        }
        assert no_send.starts == []


@pytest.mark.anyio
async def test_completed_forecast_can_be_first_archived_on_the_next_day(settings):
    codex = ResearchCodex()
    friday = AS_OF - timedelta(days=3) + timedelta(hours=6)
    ControlledClock.current = friday
    async with runtime(settings, codex, target_research_enabled=True) as (_, client):
        await seed(client, None)
        task_id, evidence = await complete_research(client, codex)
        assert evidence["forecast_sessions"][0] == "2026-06-08"

        ControlledClock.current = friday + timedelta(days=1)
        archive = await client.post(f"{ROOT}/tasks/{task_id}/archive")
        assert archive.status_code == 200, archive.text
        receipt = archive.json()
        assert receipt["created"]
        assert receipt["context_version"] == evidence["context_version"]
        assert receipt["evidence_version"] == evidence["evidence_version"]
        directory = settings.research.storage_path()
        path = directory / "notes" / f"{receipt['note_id']}.json"
        note = json.loads(path.read_text())
        assert note["basis_kind"] == "historical"
        assert json.loads(note["body"].split("\n\n", 1)[1]) == forecast(evidence)
        current_context = json.loads((directory / "current_context.json").read_text())
        assert any(
            reference["id"] == receipt["note_id"]
            and reference["context_version"] == evidence["context_version"]
            for reference in current_context["recent_notes"]
        )

        ordinary_note = await client.post(
            f"{WORKFLOW}/notes",
            json={
                "request_id": "synthetic-stale-analysis",
                "context_version": evidence["context_version"],
                "body": "合成当前分析",
            },
        )
        assert ordinary_note.status_code == 409
        assert ordinary_note.json()["code"] == "RESEARCH_STALE"
        assert len(codex.starts) == 1


@pytest.mark.anyio
async def test_archive_returns_receipt_while_index_lock_is_held(settings):
    codex = ResearchCodex()
    async with runtime(settings, codex, target_research_enabled=True) as (_, client):
        await seed(client, None)
        task_id, evidence = await complete_research(client, codex)
        directory = settings.research.storage_path()
        index = directory / "current_context.json"
        before = index.read_bytes()

        with (directory / ".export.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            async with asyncio.timeout(2):
                response = await client.post(f"{ROOT}/tasks/{task_id}/archive")
            assert response.status_code == 200, response.text
            receipt = response.json()
            note_path = directory / "notes" / f"{receipt['note_id']}.json"
            assert receipt["context_version"] == evidence["context_version"]
            assert receipt["evidence_version"] == evidence["evidence_version"]
            assert json.loads(note_path.read_text())["id"] == receipt["note_id"]
            assert index.read_bytes() == before

        context = await client.get(f"{WORKFLOW}/context")
        assert context.status_code == 200, context.text
        published = json.loads(index.read_text())
        assert receipt["note_id"] in {note["id"] for note in published["recent_notes"]}


@pytest.mark.anyio
async def test_deferred_index_publishes_despite_one_note_reexport_failure(settings, monkeypatch):
    codex = ResearchCodex()
    async with runtime(settings, codex, target_research_enabled=True) as (_, client):
        await seed(client, None)
        directory = settings.research.storage_path()
        older_notes = {}
        for index in range(2):
            saved = await client.post(
                f"{WORKFLOW}/notes",
                json={"request_id": f"synthetic-earlier-{index}", "body": f"合成旧笔记 {index}"},
            )
            assert saved.status_code == 201, saved.text
            note = saved.json()["note"]
            older_notes[directory / "notes" / f"{note['id']}.json"] = note

        task_id, evidence = await complete_research(client, codex)
        index_path = directory / "current_context.json"
        previous_index = index_path.read_bytes()
        for path in older_notes:
            path.unlink()

        with (directory / ".export.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            async with asyncio.timeout(2):
                response = await client.post(f"{ROOT}/tasks/{task_id}/archive")
            assert response.status_code == 200, response.text
            receipt = response.json()
            archived_path = directory / "notes" / f"{receipt['note_id']}.json"
            assert receipt["context_version"] == evidence["context_version"]
            assert receipt["evidence_version"] == evidence["evidence_version"]
            assert json.loads(archived_path.read_text())["id"] == receipt["note_id"]
            assert index_path.read_bytes() == previous_index

        attempts = []
        write_json = FileStorage.write_json

        def fail_first_reexport(self, path, payload):
            if path in older_notes:
                attempts.append(path)
                if len(attempts) == 1:
                    raise PermissionError("synthetic failure exporting one old note")
            write_json(self, path, payload)

        with monkeypatch.context() as patch:
            patch.setattr(FileStorage, "write_json", fail_first_reexport)
            prepared = await client.get(f"{WORKFLOW}/context")
        assert prepared.status_code == 200, prepared.text
        current = prepared.json()
        assert not current["context_cache"]["reused"]
        published = json.loads(index_path.read_text())
        assert published["context_version"] == current["context_version"]
        assert published["context_version"] != json.loads(previous_index)["context_version"]
        assert receipt["note_id"] in {note["id"] for note in published["recent_notes"]}
        failed, restored = attempts
        assert not failed.exists()
        assert json.loads(restored.read_text()) == older_notes[restored]

        cached = await client.get(f"{WORKFLOW}/context")
        assert cached.status_code == 200, cached.text
        assert cached.json()["context_cache"]["reused"]
        assert json.loads(failed.read_text()) == older_notes[failed]


@pytest.mark.anyio
async def test_note_write_and_cached_retry_report_export_failure(settings, monkeypatch):
    async with runtime(settings, ResearchCodex()) as (_, client):
        context_url = f"{WORKFLOW}/context"
        note_url = f"{WORKFLOW}/notes"
        payload = {"request_id": "synthetic-note-export-warning", "body": "合成笔记"}
        before = await client.get(context_url)
        assert before.status_code == 200, before.text
        directory = settings.research.storage_path()
        index_path = directory / "current_context.json"
        previous_index = index_path.read_bytes()
        write_json = FileStorage.write_json

        def fail_note_export(self, path, payload):
            if path.parent == directory / "notes":
                raise PermissionError("synthetic note export failure")
            write_json(self, path, payload)

        with monkeypatch.context() as patch:
            patch.setattr(FileStorage, "write_json", fail_note_export)
            saved = await client.post(note_url, json=payload)
            assert saved.status_code == 201, saved.text
            result = saved.json()
            assert result["created"]
            assert "synthetic note export failure" in result["context_warning"]
            assert index_path.read_bytes() == previous_index
            note_id = result["note"]["id"]
            note_path = directory / "notes" / f"{note_id}.json"

            prepared = await client.get(context_url)
            assert prepared.status_code == 200, prepared.text
            context = prepared.json()
            assert not context["context_cache"]["reused"]
            assert note_id in {note["id"] for note in context["recent_notes"]}

            retried = await client.post(note_url, json=payload)
            assert retried.status_code == 201, retried.text
            retry_result = retried.json()
            assert not retry_result["created"]
            assert retry_result["note"]["id"] == note_id
            assert retry_result["context_warning"] == result["context_warning"]
            assert not note_path.exists()

        prepared = await client.get(context_url)
        assert prepared.status_code == 200, prepared.text
        assert prepared.json()["context_cache"]["reused"]
        assert json.loads(note_path.read_text()) == result["note"]
        retried = await client.post(note_url, json=payload)
        assert retried.status_code == 201, retried.text
        assert retried.json() == {**result, "created": False, "context_warning": None}


@pytest.mark.anyio
async def test_note_retry_exports_file_despite_older_export_failure(settings, monkeypatch):
    async with runtime(settings, ResearchCodex()) as (_, client):
        context_url = f"{WORKFLOW}/context"
        note_url = f"{WORKFLOW}/notes"
        notes = settings.research.storage_path() / "notes"
        older = await client.post(
            note_url,
            json={"request_id": "synthetic-blocked-older-note", "body": "合成旧笔记"},
        )
        assert older.status_code == 201, older.text
        old_note = older.json()["note"]
        old_path = notes / f"{old_note['id']}.json"
        old_path.unlink()

        payload = {"request_id": "synthetic-recovered-note", "body": "合成待恢复笔记"}
        block_current = True
        write_json = FileStorage.write_json
        by_ids = ResearchDao.by_ids

        def fail_selected_exports(self, path, data):
            if path == old_path:
                raise PermissionError("synthetic older note export failure")
            if block_current and path.parent == notes:
                raise PermissionError("synthetic current note export failure")
            write_json(self, path, data)

        async def older_first(self, ids):
            rows = await by_ids(self, ids)
            return sorted(rows, key=lambda row: row.id != old_note["id"])

        with monkeypatch.context() as patch:
            patch.setattr(FileStorage, "write_json", fail_selected_exports)
            patch.setattr(ResearchDao, "by_ids", older_first)
            saved = await client.post(note_url, json=payload)
            assert saved.status_code == 201, saved.text
            receipt = saved.json()
            assert receipt["created"]
            current_path = notes / f"{receipt['note']['id']}.json"
            assert not current_path.exists()

            prepared = await client.get(context_url)
            assert prepared.status_code == 200, prepared.text
            assert not prepared.json()["context_cache"]["reused"]
            assert not current_path.exists()

            block_current = False
            retried = await client.post(note_url, json=payload)
            assert retried.status_code == 201, retried.text
            result = retried.json()
            assert not result["created"]
            assert result["note"]["id"] == receipt["note"]["id"]
            assert "synthetic older note export failure" in result["context_warning"]
            assert json.loads(current_path.read_text()) == receipt["note"]
            assert not old_path.exists()

        recovered = await client.post(note_url, json=payload)
        assert recovered.status_code == 201, recovered.text
        assert recovered.json() == {**receipt, "created": False, "context_warning": None}
        assert json.loads(old_path.read_text()) == old_note


@pytest.mark.anyio
async def test_cached_context_remains_readable_when_note_reexport_fails(settings):
    async with runtime(settings, ResearchCodex()) as (_, client):
        saved = await client.post(
            f"{WORKFLOW}/notes",
            json={"request_id": "synthetic-cached-note", "body": "合成旧笔记"},
        )
        assert saved.status_code == 201, saved.text
        note = saved.json()["note"]
        directory = settings.research.storage_path()
        path = directory / "notes" / f"{note['id']}.json"
        index = directory / "current_context.json"
        before = index.read_bytes()
        path.unlink()
        path.parent.rmdir()
        path.parent.write_text("synthetic obstruction at the notes directory")

        cached = await client.get(f"{WORKFLOW}/context")
        assert cached.status_code == 200, cached.text
        assert cached.json()["context_cache"]["reused"]
        assert cached.json()["context_version"] == json.loads(before)["context_version"]
        assert index.read_bytes() == before
        assert path.parent.is_file()

        path.parent.unlink()
        recovered = await client.get(f"{WORKFLOW}/context")
        assert recovered.status_code == 200, recovered.text
        assert recovered.json()["context_cache"]["reused"]
        assert json.loads(path.read_text()) == note


@pytest.mark.anyio
async def test_cached_context_reexports_older_notes_outside_display_limit(settings):
    settings = settings.model_copy(
        update={"research": settings.research.model_copy(update={"context_note_limit": 1})}
    )
    codex = ResearchCodex()
    async with runtime(settings, codex, target_research_enabled=True) as (_, client):
        await seed(client, None)
        saved = await client.post(
            f"{WORKFLOW}/notes",
            json={"request_id": "synthetic-earlier-note", "body": "合成旧研究正文"},
        )
        assert saved.status_code == 201, saved.text
        note = saved.json()["note"]
        path = settings.research.storage_path() / "notes" / f"{note['id']}.json"
        path.unlink()

        task_id, _ = await complete_research(client, codex)
        archive = await client.post(f"{ROOT}/tasks/{task_id}/archive")
        assert archive.status_code == 200, archive.text
        assert not path.exists()
        cached = await client.get(f"{WORKFLOW}/context")
        assert cached.status_code == 200, cached.text
        current = cached.json()
        assert current["context_cache"]["reused"]
        assert [reference["id"] for reference in current["recent_notes"]] == [
            archive.json()["note_id"]
        ]
        assert json.loads(path.read_text()) == note


@pytest.mark.anyio
async def test_archive_retries_file_export_after_database_commit(settings):
    codex = ResearchCodex()
    async with runtime(settings, codex, target_research_enabled=True) as (app, client):
        await seed(client, None)
        task_id, _ = await complete_research(client, codex)

        notes = settings.research.storage_path() / "notes"
        notes.write_text("synthetic file at the export directory")
        archive = f"{ROOT}/tasks/{task_id}/archive"
        result = f"{ROOT}/tasks/{task_id}/result"
        failed = await client.post(archive)
        assert failed.status_code == 503
        assert failed.json()["code"] == "TARGET_RESEARCH_NOTE_EXPORT_FAILED"
        pending = (await client.get(result)).json()
        assert pending["archived_note_id"] is None
        assert pending["note_export_pending"]
        async with app.state.session_factory() as session:
            (stored,) = await ResearchDao(session).rows("agent_note")

        notes.unlink()
        ControlledClock.current = AS_OF + timedelta(days=1)
        retried = await client.post(archive)
        assert retried.status_code == 200, retried.text
        assert retried.json()["note_id"] == stored.id
        assert retried.json()["created"] is False
        assert json.loads((notes / f"{stored.id}.json").read_text()) == stored.as_dict()
        assert (await client.get(result)).json()["archived_note_id"] == stored.id
        current_context = json.loads((notes.parent / "current_context.json").read_text())
        assert stored.id in {reference["id"] for reference in current_context["recent_notes"]}


@pytest.mark.anyio
@pytest.mark.parametrize("corruption", ["malformed-json", "wrong-body", "wrong-field-type"])
async def test_conflicting_note_export_requires_explicit_repair(settings, corruption):
    codex = ResearchCodex()
    async with runtime(settings, codex, target_research_enabled=True) as (app, client):
        await seed(client, None)
        task_id, _ = await complete_research(client, codex)
        archive = f"{ROOT}/tasks/{task_id}/archive"
        result = f"{ROOT}/tasks/{task_id}/result"
        first = await client.post(archive)
        assert first.status_code == 200, first.text
        note_id = first.json()["note_id"]
        path = settings.research.storage_path() / "notes" / f"{note_id}.json"
        exported = json.loads(path.read_text())
        if corruption == "malformed-json":
            contents = "{"
        elif corruption == "wrong-body":
            contents = json.dumps({**exported, "body": "synthetic conflicting export"})
        else:
            assert exported["strategy_revision"] == 1
            contents = json.dumps({**exported, "strategy_revision": True})
        path.write_text(contents)

        pending = (await client.get(result)).json()
        assert pending["archived_note_id"] is None
        assert pending["note_export_pending"]
        conflict = await client.post(archive)
        assert conflict.status_code == 409, conflict.text
        assert conflict.json()["code"] == "TARGET_RESEARCH_NOTE_EXPORT_CONFLICT"
        assert path.read_text() == contents

        repaired = await client.post(archive, params={"repair_export": True})
        assert repaired.status_code == 200, repaired.text
        assert repaired.json() == {**first.json(), "created": False}
        async with app.state.session_factory() as session:
            (stored,) = await ResearchDao(session).rows("agent_note")
        restored = json.loads(path.read_text())
        assert restored == stored.as_dict()
        assert type(restored["strategy_revision"]) is int
        status = (await client.get(result)).json()
        assert status["archived_note_id"] == note_id
        assert not status["note_export_pending"]


@pytest.mark.anyio
async def test_note_path_occupied_by_a_directory_does_not_block_context(settings):
    codex = ResearchCodex()
    async with runtime(settings, codex, target_research_enabled=True) as (_, client):
        await seed(client, None)
        task_id, _ = await complete_research(client, codex)
        task_url = f"{ROOT}/tasks/{task_id}"
        archive = await client.post(f"{task_url}/archive")
        assert archive.status_code == 200, archive.text
        note_id = archive.json()["note_id"]
        path = settings.research.storage_path() / "notes" / f"{note_id}.json"
        path.unlink()
        path.mkdir()

        ControlledClock.current = AS_OF + timedelta(days=1)
        context = await client.get(f"{WORKFLOW}/context")
        assert context.status_code == 200, context.text
        assert context.json()["recent_notes"][0]["id"] == note_id
        assert path.is_dir()
        result = (await client.get(f"{task_url}/result")).json()
        assert result["archived_note_id"] is None
        assert result["note_export_pending"]
        repair = await client.post(f"{task_url}/archive", params={"repair_export": True})
        assert repair.status_code == 409, repair.text
        assert repair.json()["code"] == "TARGET_RESEARCH_NOTE_EXPORT_CONFLICT"
        assert path.is_dir()


@pytest.mark.anyio
async def test_elapsed_session_expires_the_preview_and_requires_final_daily_bars(settings):
    codex = ResearchCodex()
    async with runtime(settings, codex, target_research_enabled=True) as (_, client):
        await seed(client, None)
        ControlledClock.current = AS_OF.replace(hour=14, minute=59, second=55)
        before_close = await prepare(client)
        assert before_close["forecast_sessions"][0] == "2026-06-08"
        assert not any(gap["blocking"] for gap in before_close["gaps"])

        ControlledClock.current = AS_OF.replace(hour=15, minute=0)
        stale = await client.post(f"{ROOT}/tasks", json=submission(before_close))
        assert stale.status_code == 409
        assert stale.json()["code"] == "TARGET_RESEARCH_STALE"
        after_close = await prepare(client)
        assert after_close["context_version"] != before_close["context_version"]
        assert after_close["forecast_sessions"][0] == "2026-06-09"
        blocked = await client.post(f"{ROOT}/tasks", json=submission(after_close))
        assert blocked.status_code == 409
        assert blocked.json()["code"] == "TARGET_RESEARCH_BLOCKED"
        assert not codex.starts

        ControlledClock.current = AS_OF.replace(hour=15, minute=15)
        await seed(client, None, last_bar=AS_OF.date())
        ready = await prepare(client)
        assert ready["forecast_sessions"][0] == "2026-06-09"
        assert ready["qfq"][-1]["trade_date"] == "2026-06-08"
        assert not any(gap["blocking"] for gap in ready["gaps"])


@pytest.mark.anyio
@pytest.mark.parametrize("crossing", ["before_recheck", "after_recheck"])
async def test_task_crossing_market_close_does_not_send(settings, monkeypatch, crossing):
    codex = ResearchCodex()
    codex.prepared.clear()
    async with runtime(settings, codex, target_research_enabled=True) as (app, client):
        await seed(client, None)
        ControlledClock.current = AS_OF.replace(hour=14, minute=59, second=55)
        evidence = await prepare(client)
        codex.reply = json.dumps(forecast(evidence), ensure_ascii=False)
        codex.complete.set()
        close = AS_OF.replace(hour=15, minute=0, second=5)
        if crossing == "after_recheck":
            original = app.state.agent_task_service._allow_send

            async def cross_close(*args):
                outbound = await original(*args)
                ControlledClock.current = close
                return outbound

            monkeypatch.setattr(app.state.agent_task_service, "_allow_send", cross_close)

        posted = await client.post(f"{ROOT}/tasks", json=submission(evidence))
        assert posted.status_code == 202, posted.text
        await asyncio.wait_for(codex.prepare_entered.wait(), timeout=3)
        if crossing == "before_recheck":
            ControlledClock.current = close
        codex.prepared.set()
        final = await snapshot(client, posted.json()["task_id"], "failed", "succeeded")
        assert final["error_code"] == "TARGET_RESEARCH_STALE"
        assert not codex.starts


@pytest.mark.anyio
@pytest.mark.parametrize(
    "change",
    [
        "stale-at-submit",
        "stale-before-send",
        "removed-before-send",
        "strategy-before-send",
        "date-before-send",
    ],
)
async def test_rechecks_material_and_scope(settings, change):
    codex = ResearchCodex()
    codex.prepared.clear()
    async with runtime(settings, codex, target_research_enabled=True) as (_, client):
        await seed(client, None)
        evidence = await prepare(client)

        async def change_material():
            if change == "removed-before-send":
                assert (await client.delete(f"/api/v1/research-targets/{SYMBOL}")).is_success
            elif change == "strategy-before-send":
                url = "/api/v1/strategies/default"
                document = (await client.get(url)).json()
                response = await client.put(
                    url,
                    json={
                        "name": document["name"],
                        "description": document["description"],
                        "symbols": document["symbols"],
                        "markdown": document["markdown"] + "\n合成修订",
                        "expected_generation": document["generation"],
                    },
                )
                assert response.is_success, response.text
            elif change == "date-before-send":
                ControlledClock.current += timedelta(days=1)
            else:
                await seed(client, None, close="2.00")

        if change == "stale-at-submit":
            await change_material()
        posted = await client.post(f"{ROOT}/tasks", json=submission(evidence))
        if change == "stale-at-submit":
            assert posted.status_code == 409
            assert posted.json()["code"] == "TARGET_RESEARCH_STALE"
        else:
            assert posted.status_code == 202
            async with asyncio.timeout(3):
                await codex.prepare_entered.wait()
            await change_material()
            codex.prepared.set()
            final = await snapshot(client, posted.json()["task_id"], "failed")
            assert final["error_code"] == "TARGET_RESEARCH_STALE"
        assert codex.starts == []


@pytest.mark.anyio
@pytest.mark.parametrize("missing", ["calendar", "history", "future-sessions"])
async def test_gap_blocks_submission(settings, missing):
    codex = ResearchCodex()
    async with runtime(settings, codex, target_research_enabled=True) as (_, client):
        if missing == "history":
            assert (
                await client.post(
                    "/api/v1/research-targets", json={"symbol": SYMBOL, "name": "合成 ETF"}
                )
            ).is_success
        else:
            await seed(client, None, calendar=missing != "calendar", end=AS_OF.date())
        evidence = await prepare(client)
        assert any(gap["blocking"] for gap in evidence["gaps"])
        reply = await client.post(f"{ROOT}/tasks", json=submission(evidence))
        assert reply.status_code == 409
        assert reply.json()["code"] == "TARGET_RESEARCH_BLOCKED"
        assert not codex.starts


@pytest.mark.anyio
@pytest.mark.parametrize(
    "reason", ["malformed", "wrong-term", "unknown-reference", "cancel", "timeout"]
)
async def test_failed_or_cancelled_output_cannot_be_archived(settings, monkeypatch, reason):
    codex = ResearchCodex()
    if reason == "timeout":
        monkeypatch.setattr(agent_tasks, "TASK_TIMEOUT", 0.25)
    async with runtime(settings, codex, target_research_enabled=True) as (_, client):
        await seed(client, None)
        evidence = await prepare(client)
        payload = forecast(evidence)
        if reason == "wrong-term":
            payload["end_session"] = "2030-01-01"
        if reason == "unknown-reference":
            payload["scenarios"]["improvement"]["supporting_evidence"][0]["ref"] = "qfq:2030-01-01"
        codex.reply = "invalid JSON" if reason == "malformed" else json.dumps(payload)
        posted = await client.post(f"{ROOT}/tasks", json=submission(evidence))
        assert posted.status_code == 202, posted.text
        task_id = posted.json()["task_id"]
        async with asyncio.timeout(3):
            await codex.start_entered.wait()
        if reason == "cancel":
            stopped = await client.post(f"/api/v1/agent/tasks/{task_id}/cancel")
            assert stopped.is_success
            async with asyncio.timeout(3):
                await codex.interrupt_requested.wait()
            codex.stop_status = "interrupted"
        if reason != "timeout":
            codex.complete.set()
        expected = (
            "interrupted"
            if reason == "timeout"
            else "cancelled"
            if reason == "cancel"
            else "failed"
        )
        final = await snapshot(client, task_id, expected)
        if expected == "failed":
            assert final["error_code"] == "TARGET_RESEARCH_INVALID_RESULT"
        if reason == "timeout":
            assert final["error_code"] == "AGENT_TASK_TIMEOUT"
        assert (await client.get(f"{ROOT}/tasks/{task_id}/result")).status_code == 404
        assert (await client.post(f"{ROOT}/tasks/{task_id}/archive")).status_code == 404


async def test_target_research_uses_frozen_supplement_and_rejects_stale_submission(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.research.data.sources.hithink.enabled = True
    monkeypatch.setattr("app.services.workflow_data.datetime", ControlledClock)
    monkeypatch.setattr("app.services.research_supplement.datetime", ControlledClock)
    day = date(2026, 6, 5)
    value = NetValue(nav_date=1780588800000, unit_nav="1.02", adj_nav=None)
    nav = AsyncMock(return_value=(value, day, "a" * 64, AS_OF))
    daily = AsyncMock(side_effect=DomainError("合成日线故障"))
    monkeypatch.setattr(HithinkProvider, "nav", nav)
    monkeypatch.setattr(HithinkProvider, "daily", daily)
    async with runtime(settings, ResearchCodex(), target_research_enabled=True) as (_, client):
        await seed(client, None)
        before = await prepare(client)
        assert before["hithink"] is None
        nav.assert_not_awaited()
        response = await client.post(f"{WORKFLOW}/materials/prepare", json={"symbol": SYMBOL})
        assert response.status_code == 200, response.text
        errors = response.json()["collection"]["diagnostics"][0]["hithink_errors"]
        assert errors == {"daily": "合成日线故障"}
        after = await prepare(client)
        assert after["context_version"] != before["context_version"]
        assert after["hithink"]["unit_nav"] == "1.02"
        assert after["hithink"]["nav_date"] == day.isoformat()
        assert after["hithink"]["prices_match"] is None
        assert any("合成日线故障" in gap["reason"] and not gap["blocking"] for gap in after["gaps"])
        stale = await client.post(f"{ROOT}/tasks", json=submission(before))
        assert stale.json()["code"] == "TARGET_RESEARCH_STALE"
        nav.assert_awaited_once()
        daily.assert_awaited_once()
