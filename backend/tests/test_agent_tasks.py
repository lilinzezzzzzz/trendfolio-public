"""Project task behavior with a synthetic Codex peer and isolated SQLite databases."""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest
from openai_codex.errors import (
    CodexRpcError,
    InvalidParamsError,
    InvalidRequestError,
    TransportClosedError,
)
from openai_codex.types import TurnStatus

from app.application import create_app
from app.errors import DependencyUnavailable, StateConflict
from app.infrastructure.agents import codex as codex_adapter
from app.infrastructure.agents.codex import CodexHarness, _PreparedCodexTask, chat_turn
from app.infrastructure.agents.protocol import AgentReply, AgentTurnResult
from app.models.agent_task import AgentExecutionSlot, AgentTaskRecord
from app.schemas.agent import AgentMessage, AgentStreamMessage
from app.services import agent_tasks

ROOT = "/api/v1/agent"
TASKS = ROOT + "/tasks"
SCOPE = "a" * 64
OTHER = "b" * 64


class SyntheticCodex:
    def __init__(self):
        self.scope = SCOPE
        self.session_id = str(uuid4())
        self.turn_id = str(uuid4())
        self.start_entered = asyncio.Event()
        self.prepare_entered = asyncio.Event()
        self.preview_sent = asyncio.Event()
        self.prepared = asyncio.Event()
        self.prepared.set()
        self.complete = asyncio.Event()
        self.interrupt_requested = asyncio.Event()
        self.start_receipt_lost = False
        self.observe_lost = False
        self.interrupt_receipt_lost = False
        self.stop_status = "completed"
        self.scope_checked = 0
        self.starts = []
        self.resumes = []
        self.settled = False
        self.settlement_probes = []
        self.send = AsyncMock(side_effect=AssertionError("unexpected legacy send"))

    async def task_scope(self, project_directory):
        self.scope_checked += 1
        return self.scope

    @asynccontextmanager
    async def prepare_task(self, project_directory, scope_id, session_id):
        self.prepare_entered.set()
        await self.prepared.wait()
        await self.verify_scope(scope_id)
        self.resumes.append(session_id)
        yield self

    async def verify_scope(self, scope_id):
        if self.scope != scope_id:
            raise StateConflict("AGENT_TASK_SCOPE_CHANGED", "synthetic account switch")

    async def start(self, message, submission_id):
        self.starts.append((message, submission_id))
        self.start_entered.set()
        if self.start_receipt_lost:
            raise OSError("synthetic lost turn/start response")
        return self.turn_id

    async def observe(self, turn_id, publish):
        if self.observe_lost:
            raise OSError("synthetic lost notification stream")
        await publish(
            AgentStreamMessage(
                message=AgentMessage(id="synthetic-answer", role="assistant", text="合成回复")
            )
        )
        self.preview_sent.set()
        await self.complete.wait()
        return AgentTurnResult(self.stop_status, "合成回复")

    async def interrupt(self, turn_id):
        self.interrupt_requested.set()
        if self.interrupt_receipt_lost:
            raise OSError("synthetic lost interrupt acknowledgment")

    async def task_turn_settled(
        self, project_directory, scope_id, session_id, turn_id, submission_id
    ):
        self.settlement_probes.append((scope_id, session_id, turn_id, submission_id))
        return self.settled and self.scope == scope_id


@asynccontextmanager
async def runtime(settings, codex, *, target_research_enabled=False):
    app = create_app(
        settings.model_copy(
            update={
                "agent_tasks_enabled": True,
                "agent_target_research_enabled": target_research_enabled,
            }
        )
    )
    app.state.agent_service.harness = codex
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client,
    ):
        assert (
            await client.put(ROOT + "/connection", json={"harness": "codex"})
        ).status_code == 200
        yield app, client


def payload(*, scope=SCOPE, conversation_id=None):
    return {
        "task_scope_id": scope,
        "client_request_id": str(uuid4()),
        "conversation_id": conversation_id,
        "message": "合成提问",
    }


async def snapshot(client, identifier, *states):
    async with asyncio.timeout(3):
        while True:
            response = await client.get(f"{TASKS}/{identifier}")
            assert response.status_code == 200
            task = response.json()
            if task["status"] in states:
                return task
            await asyncio.sleep(0.01)


def lookup_params(request):
    return {key: request[key] for key in ("task_scope_id", "client_request_id")}


def subscription(
    app, identifier, *, disconnect_after_preview=False, disconnect_at_seq=None, after_seq=0
):
    events = []
    disconnect = asyncio.Event()
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": f"{TASKS}/{identifier}/events",
        "root_path": "",
        "query_string": f"after_seq={after_seq}".encode(),
        "headers": [(b"host", b"testserver")],
    }

    async def receive():
        await disconnect.wait()
        return {"type": "http.disconnect"}

    async def send(event):
        if event["type"] == "http.response.start":
            assert event["status"] == 200
            assert dict(event["headers"])[b"content-type"] == b"application/jsonl"
        elif event["body"]:
            frame = json.loads(event["body"])
            events.append(frame)
            if disconnect_after_preview and frame["type"] == "preview":
                disconnect.set()
            if disconnect_at_seq is not None and frame.get("seq") == disconnect_at_seq:
                disconnect.set()

    return asyncio.create_task(app(scope, receive, send)), events


async def test_lost_receipt_exact_lookup_binding_and_independent_subscriptions(
    settings, monkeypatch
):
    codex = SyntheticCodex()
    async with runtime(settings, codex) as (app, client):
        service = app.state.agent_task_service
        request = payload()
        original = service._admit
        committed = asyncio.Event()
        deliver_receipt = asyncio.Event()

        async def admit_without_receipt(data, research=None):
            result = await original(data, research)
            committed.set()
            await deliver_receipt.wait()
            return result

        monkeypatch.setattr(service, "_admit", admit_without_receipt)
        post = asyncio.create_task(client.post(TASKS, json=request))
        try:
            async with asyncio.timeout(3):
                await committed.wait()
            post.cancel()
            with pytest.raises(asyncio.CancelledError):
                await post
        finally:
            deliver_receipt.set()
        monkeypatch.setattr(service, "_admit", original)

        async with asyncio.timeout(3):
            await codex.preview_sent.wait()
        found = await client.get(TASKS, params=lookup_params(request))
        (task,) = found.json()["tasks"]
        identifier = task["task_id"]
        assert task["status"] == "running"
        assert task["conversation_id"] == codex.session_id
        assert codex.starts == [("合成提问", identifier)]
        assert (await client.post(TASKS, json=request)).status_code == 200
        assert (
            await client.post(TASKS, json={**request, "message": "不同正文"})
        ).status_code == 409
        assert (
            await client.post(ROOT + "/messages", json={"message": "旧入口"})
        ).status_code == 409
        assert (
            '"CHAT_BUSY"'
            in (await client.post(ROOT + "/messages/stream", json={"message": "旧流式入口"})).text
        )
        codex.send.assert_not_awaited()

        disconnected, previews = subscription(app, identifier, disconnect_after_preview=True)
        await asyncio.wait_for(disconnected, 3)
        assert previews[-1]["messages"][0]["text"] == "合成回复"
        assert not codex.interrupt_requested.is_set()
        replay, first = subscription(app, identifier)
        live, second = subscription(app, identifier, after_seq=task["last_seq"])
        codex.complete.set()
        await asyncio.wait_for(asyncio.gather(replay, live), 3)
        assert [e["seq"] for e in first if e["type"] == "state"] == [1, 2, 3, 4]
        assert [e["seq"] for e in second if e["type"] == "state"] == [4]
        assert first[-1]["task"]["status"] == second[-1]["task"]["status"] == "succeeded"
        found = await client.get(TASKS, params=lookup_params(request))
        assert found.json()["tasks"][0]["status"] == "succeeded"

        followup = await client.post(TASKS, json=payload(conversation_id=codex.session_id))
        assert followup.status_code == 202
        await snapshot(client, followup.json()["task_id"], "succeeded")
        assert codex.resumes == [None, codex.session_id]


async def test_scope_switch_and_unbound_legacy_session_denied(settings):
    codex = SyntheticCodex()
    codex.complete.set()
    async with runtime(settings, codex) as (_, client):
        request = payload()
        created = await client.post(TASKS, json=request)
        identifier = created.json()["task_id"]
        await snapshot(client, identifier, "succeeded")
        unbound = await client.post(TASKS, json=payload(conversation_id=str(uuid4())))
        assert unbound.json()["code"] == "AGENT_TASK_SESSION_UNVERIFIED"

        codex.scope = OTHER
        assert (await client.get(f"{TASKS}/{identifier}")).status_code == 404
        assert (await client.get(f"{TASKS}/{identifier}/events")).status_code == 404
        assert (await client.post(f"{TASKS}/{identifier}/cancel")).status_code == 404
        assert (await client.get(TASKS, params=lookup_params(request))).status_code == 409
        attempt = await client.post(
            TASKS, json=payload(scope=OTHER, conversation_id=codex.session_id)
        )
        assert attempt.json()["code"] == "AGENT_TASK_SESSION_UNVERIFIED"
        codex.scope = None
        assert (await client.get(ROOT + "/connection")).json()["task_scope_id"] is None
        assert (await client.post(TASKS, json=payload())).status_code == 409
        assert len(codex.starts) == 1


async def test_cancel_before_first_prompt_retains_bound_session_id_across_restart(settings):
    codex = SyntheticCodex()
    codex.prepared.clear()
    async with runtime(settings, codex) as (_, client):
        response = await client.post(TASKS, json=payload())
        identifier = response.json()["task_id"]
        async with asyncio.timeout(3):
            await codex.prepare_entered.wait()
        cancelled = await client.post(f"{TASKS}/{identifier}/cancel")
        assert cancelled.status_code == 202
        codex.prepared.set()
        result = await snapshot(client, identifier, "cancelled")
        assert result["conversation_id"] == codex.session_id
        assert codex.starts == []

    async with runtime(settings, codex) as (_, client):
        result = await snapshot(client, identifier, "cancelled")
        assert result["conversation_id"] == codex.session_id
        assert codex.starts == []


@pytest.mark.parametrize(
    ("upstream_status", "ack_lost", "expected"),
    [
        ("completed", False, "succeeded"),
        ("interrupted", False, "cancelled"),
        ("interrupted", True, "interrupted"),
    ],
)
async def test_interrupt_acknowledgment_is_not_terminal(
    settings, upstream_status, ack_lost, expected
):
    codex = SyntheticCodex()
    codex.stop_status = upstream_status
    codex.interrupt_receipt_lost = ack_lost
    async with runtime(settings, codex) as (_, client):
        response = await client.post(TASKS, json=payload())
        identifier = response.json()["task_id"]
        async with asyncio.timeout(3):
            await codex.preview_sent.wait()
        assert (await client.post(f"{TASKS}/{identifier}/cancel")).status_code == 202
        await asyncio.wait_for(codex.interrupt_requested.wait(), 3)
        waiting = await client.post(f"{TASKS}/{identifier}/cancel")
        assert waiting.status_code == 202
        assert waiting.json()["status"] == "running"
        codex.complete.set()
        terminal = await snapshot(client, identifier, expected)
        cancelled = await client.post(f"{TASKS}/{identifier}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json() == terminal


@pytest.mark.parametrize("ack_lost", [False, True])
async def test_unknown_execution_remains_busy_on_restart_until_settlement(settings, ack_lost):
    codex = SyntheticCodex()
    codex.start_receipt_lost = ack_lost
    codex.observe_lost = not ack_lost
    async with runtime(settings, codex) as (_, client):
        request = payload()
        identifier = (await client.post(TASKS, json=request)).json()["task_id"]
        await snapshot(client, identifier, "interrupted")
        assert (await client.post(TASKS, json=request)).json()["task_id"] == identifier
        assert (await client.post(TASKS, json=payload())).status_code == 409

    async with runtime(settings, codex) as (app, client):
        assert len(codex.starts) == 1
        assert (await client.post(TASKS, json=payload())).status_code == 409
        codex.settled = True
        await app.state.agent_task_service._recheck_slot()
        assert codex.settlement_probes[-1] == (
            SCOPE,
            codex.session_id,
            None if ack_lost else codex.turn_id,
            identifier,
        )
        assert len(codex.starts) == 1
        codex.start_receipt_lost = codex.observe_lost = False
        codex.complete.set()
        next_task = await client.post(TASKS, json=payload())
        assert next_task.status_code == 202
        await snapshot(client, next_task.json()["task_id"], "succeeded")


async def test_failed_binding_commit_leaves_no_prompt_and_releases_slot(settings, monkeypatch):
    codex = SyntheticCodex()
    record = agent_tasks._append_state

    def fail_bind(db, row):
        if row.status == "running" and row.conversation_id is not None:
            raise RuntimeError("synthetic binding transaction failure")
        record(db, row)

    monkeypatch.setattr(agent_tasks, "_append_state", fail_bind)
    async with runtime(settings, codex) as (app, client):
        identifier = (await client.post(TASKS, json=payload())).json()["task_id"]
        result = await snapshot(client, identifier, "failed")
        assert result["conversation_id"] is None
        assert codex.starts == []
        async with app.state.session_factory() as db:
            row = await db.get(AgentTaskRecord, UUID(identifier))
            assert row.last_seq == 3
            assert (
                await db.get(AgentExecutionSlot, str(app.state.agent_service.project_directory))
                is None
            )


async def test_codex_interrupt_retries_the_same_turn_during_admission(tmp_path):
    peer = AsyncMock()
    peer.turn_interrupt.side_effect = [
        InvalidRequestError(-32600, "no active turn to interrupt"),
        None,
    ]
    prepared = _PreparedCodexTask(peer, tmp_path, "synthetic-thread")
    await prepared.interrupt("synthetic-turn")
    assert [call.args for call in peer.turn_interrupt.await_args_list] == [
        ("synthetic-thread", "synthetic-turn"),
        ("synthetic-thread", "synthetic-turn"),
    ]


@pytest.mark.parametrize("stream", [False, True])
async def test_legacy_lost_start_receipt_reconciles_after_restart(settings, monkeypatch, stream):
    codex = SyntheticCodex()
    starts = []
    history_visible = False
    status = TurnStatus.in_progress

    async def lost_receipt(thread_id, items, *, params, for_handle):
        assert thread_id == codex.session_id
        assert items == [{"type": "text", "text": "合成旧请求"}]
        assert for_handle
        starts.append(params["clientUserMessageId"])
        async with app.state.session_factory() as db:
            slot = await db.get(AgentExecutionSlot, str(app.state.agent_service.project_directory))
            assert str(slot.legacy_submission_id) == starts[-1]
            assert slot.may_have_sent and slot.turn_id is None
        raise TransportClosedError("synthetic missing start reply")

    async def legacy_send(*, message, progress, **kwargs):
        if starts:
            return AgentReply(session_id=codex.session_id, reply="合成旧回复")
        thread = SimpleNamespace(
            id=codex.session_id,
            _codex=SimpleNamespace(_client=SimpleNamespace(_start_turn=lost_receipt)),
        )
        try:
            async with chat_turn(thread, message, progress):
                pytest.fail("The intercepted start has no acknowledgment")
        except TransportClosedError:
            raise DependencyUnavailable("CHAT_UNAVAILABLE", "合成回执丢失") from None

    async def native_history(method, params, **kwargs):
        assert params["threadId"] == codex.session_id
        if method == "thread/items/list":
            assert params["turnId"] is None
            entries = (
                [
                    SimpleNamespace(
                        item={"type": "userMessage", "clientId": starts[0]}, turn_id=codex.turn_id
                    ),
                ]
                if history_visible
                else [
                    SimpleNamespace(
                        item={"type": "userMessage", "clientId": "unrelated"}, turn_id="unrelated"
                    ),
                ]
            )
            return SimpleNamespace(data=entries, next_cursor=None)
        assert method == "thread/turns/list"
        return SimpleNamespace(
            data=[
                SimpleNamespace(
                    id=codex.turn_id,
                    status=status,
                    completed_at=None if status == TurnStatus.in_progress else 1,
                )
            ]
        )

    @asynccontextmanager
    async def history_client(config):
        yield SimpleNamespace(request=native_history)

    history = CodexHarness("synthetic")
    monkeypatch.setattr(history, "_task_client", history_client)
    monkeypatch.setattr(codex_adapter, "_task_scope", AsyncMock(return_value=SCOPE))
    monkeypatch.setattr(agent_tasks, "RECHECK_INTERVAL", 600)
    codex.send = AsyncMock(side_effect=legacy_send)
    codex.task_turn_settled = history.task_turn_settled
    legacy = ROOT + ("/messages/stream" if stream else "/messages")

    async with runtime(settings, codex) as (app, client):
        response = await client.post(legacy, json={"message": "合成旧请求"})
        if stream:
            assert response.json()["code"] == "CHAT_UNAVAILABLE"
        else:
            assert response.status_code == 503
        assert len(starts) == 1

    async with runtime(settings, codex) as (app, client):
        tasks = app.state.agent_task_service

        async def assert_busy():
            await tasks._recheck_slot()
            assert (
                await client.post(ROOT + "/messages", json={"message": "探测"})
            ).status_code == 409
            assert (await client.post(TASKS, json=payload())).status_code == 409
            assert codex.send.await_count == 1

        await assert_busy()
        history_visible = True
        await assert_busy()
        status = TurnStatus.completed
        await tasks._recheck_slot()
        assert (
            await client.post(ROOT + "/messages", json={"message": "后续旧请求"})
        ).status_code == 200
        codex.complete.set()
        response = await client.post(TASKS, json=payload())
        assert response.status_code == 202
        await snapshot(client, response.json()["task_id"], "succeeded")


async def test_legacy_confirmed_start_rejection_releases_slot(settings):
    codex = SyntheticCodex()

    async def reject_start(*args, **kwargs):
        raise InvalidParamsError(-32602, "synthetic invalid turn params")

    async def legacy_send(*, message, progress, **kwargs):
        thread = SimpleNamespace(
            id=codex.session_id,
            _codex=SimpleNamespace(_client=SimpleNamespace(_start_turn=reject_start)),
        )
        try:
            async with chat_turn(thread, message, progress):
                pytest.fail("The request was rejected before dispatch")
        except CodexRpcError:
            raise DependencyUnavailable("CHAT_UNAVAILABLE", "合成请求被拒绝") from None

    codex.send = AsyncMock(side_effect=legacy_send)
    async with runtime(settings, codex) as (app, client):
        assert (
            await client.post(ROOT + "/messages", json={"message": "合成拒绝"})
        ).status_code == 503
        async with app.state.session_factory() as db:
            assert (
                await db.get(AgentExecutionSlot, str(app.state.agent_service.project_directory))
                is None
            )


async def test_concurrent_submissions_share_one_task_and_one_slot(settings):
    codex = SyntheticCodex()
    async with runtime(settings, codex) as (_, client):
        request = payload()
        responses = await asyncio.gather(
            client.post(TASKS, json=request),
            client.post(TASKS, json=request),
        )
        assert sorted(item.status_code for item in responses) == [200, 202]
        identifier = responses[0].json()["task_id"]
        assert responses[1].json()["task_id"] == identifier
        await asyncio.wait_for(codex.start_entered.wait(), timeout=3)
        blocked = await client.post(TASKS, json=payload())
        assert blocked.status_code == 409
        assert blocked.json()["code"] == "CHAT_BUSY"
        codex.complete.set()
        await snapshot(client, identifier, "succeeded")
        assert codex.starts == [(request["message"], identifier)]
