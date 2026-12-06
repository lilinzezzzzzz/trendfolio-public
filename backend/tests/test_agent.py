import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from openai_codex.generated.v2_all import (
    AgentMessageDeltaNotification,
    AskForApproval,
    ItemCompletedNotification,
    ItemStartedNotification,
    SandboxPolicy,
    TurnCompletedNotification,
)
from openai_codex.models import Notification
from openai_codex.types import TurnStatus

from app.application import create_app
from app.config import PROJECT_ROOT
from app.errors import AppError
from app.infrastructure.agents import codex as codex_harness
from app.schemas.agent import AgentSelection

CONNECTION = "/api/v1/agent/connection"
CONVERSATIONS = "/api/v1/agent/conversations"
MESSAGES = "/api/v1/agent/messages"
STREAM = MESSAGES + "/stream"


def fake_reader(monkeypatch, responses):
    codex = Mock(initialize=AsyncMock(), request=AsyncMock(side_effect=responses))
    context = AsyncMock()
    context.__aenter__.return_value = codex
    monkeypatch.setattr(codex_harness, "AsyncCodexClient", Mock(return_value=context))
    return codex


def project_thread(identifier, directory=PROJECT_ROOT):
    return SimpleNamespace(
        id=str(identifier),
        cwd=SimpleNamespace(root=str(directory)),
        name="合成项目会话",
        updated_at=1795419000,
        ephemeral=False,
    )


def test_agent_connection_persists_the_selection_and_owns_the_project_path(client, monkeypatch):
    launch = Mock()
    monkeypatch.setattr(codex_harness, "AsyncCodexClient", launch)
    assert client.get(CONNECTION).json() == {
        "harness": None,
        "project_directory": str(PROJECT_ROOT),
        "task_scope_id": None,
        "task_submission_enabled": False,
    }
    assert client.get(CONVERSATIONS).json()["code"] == "AGENT_NOT_CONFIGURED"
    assert (
        client.put(CONNECTION, json={"harness": "codex", "project_directory": "/tmp"}).status_code
        == 422
    )
    saved = client.put(CONNECTION, json={"harness": "codex"})
    assert saved.status_code == 200
    assert client.get(CONNECTION).json() == saved.json()
    assert saved.json()["harness"] == "codex"
    assert client.put(CONNECTION, json={"harness": None}).status_code == 200
    assert client.get(CONVERSATIONS).json()["code"] == "AGENT_NOT_CONFIGURED"
    launch.assert_not_called()


def test_agent_filters_before_pagination_and_returns_only_safe_metadata(client, monkeypatch):
    def thread(path, *, ephemeral=False):
        return SimpleNamespace(
            id=str(uuid4()),
            cwd=SimpleNamespace(root=str(path)),
            name="合成 Trendfolio 会话",
            updated_at=1795419000,
            ephemeral=ephemeral,
            preview="不可返回的合成正文",
        )

    valid = thread(PROJECT_ROOT)
    codex = Mock(initialize=AsyncMock())
    codex.request = AsyncMock(
        return_value=SimpleNamespace(
            data=[
                valid,
                thread(PROJECT_ROOT.with_name(PROJECT_ROOT.name + "-other")),
                thread(PROJECT_ROOT / "backend"),
                thread(PROJECT_ROOT, ephemeral=True),
            ],
            next_cursor="synthetic-next",
        )
    )
    context = AsyncMock()
    context.__aenter__.return_value = codex
    monkeypatch.setattr(codex_harness, "AsyncCodexClient", Mock(return_value=context))

    assert client.put(CONNECTION, json={"harness": "codex"}).status_code == 200
    response = client.get(CONVERSATIONS, params={"cursor": "synthetic-page"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["next_cursor"] == "synthetic-next"
    assert len(payload["conversations"]) == 1
    row = payload["conversations"][0]
    assert set(row) == {"id", "title", "updated_at"}
    assert row["id"] == valid.id

    method, params = codex.request.await_args.args
    assert method == "thread/list"
    assert params["cwd"] == str(PROJECT_ROOT)
    assert params["cursor"] == "synthetic-page"
    assert params["currentAccountOnly"] is True
    assert params["useStateDbOnly"] is True


def test_agent_history_returns_scoped_paginated_chat_text_only(client, monkeypatch):
    identifier = uuid4()
    codex = fake_reader(
        monkeypatch,
        [
            SimpleNamespace(data=[], next_cursor="synthetic-list-cursor"),
            SimpleNamespace(data=[project_thread(identifier)], next_cursor=None),
            SimpleNamespace(
                data=[
                    SimpleNamespace(
                        item={"id": "assistant", "type": "agentMessage", "text": "答复"}
                    ),
                    SimpleNamespace(
                        item={"id": "tool", "type": "commandExecution", "text": "内部"}
                    ),
                    SimpleNamespace(
                        item={
                            "id": "user",
                            "type": "userMessage",
                            "content": [{"type": "text", "text": "提问"}],
                        }
                    ),
                ],
                next_cursor="synthetic-history-cursor",
            ),
        ],
    )
    assert client.put(CONNECTION, json={"harness": "codex"}).status_code == 200
    response = client.get(f"{CONVERSATIONS}/{identifier}", params={"cursor": "synthetic-page"})
    assert response.status_code == 200
    assert response.json()["messages"] == [
        {"id": "user", "role": "user", "text": "提问"},
        {"id": "assistant", "role": "assistant", "text": "答复"},
    ]
    assert response.json()["next_cursor"] == "synthetic-history-cursor"
    method, params = codex.request.await_args.args
    assert method == "thread/items/list"
    assert params["cursor"] == "synthetic-page"


@pytest.mark.parametrize(
    ("status", "completed_at", "expected_status"),
    [
        (TurnStatus.interrupted, None, None),
        (TurnStatus.interrupted, 1795419003, "interrupted"),
        (TurnStatus.completed, 1795419003, "completed"),
    ],
)
def test_agent_history_names_an_unnamed_thread_and_skips_tool_events(
    client, monkeypatch, status, completed_at, expected_status
):
    identifier = uuid4()
    thread = project_thread(identifier)
    thread.name = None
    thread.preview = "  合成首条\n\n 消息 "
    codex = fake_reader(
        monkeypatch,
        [
            SimpleNamespace(data=[thread], next_cursor=None),
            SimpleNamespace(data=[SimpleNamespace(status=status, completed_at=completed_at)]),
            SimpleNamespace(
                data=[SimpleNamespace(item={"id": "tool", "type": "commandExecution"})],
                next_cursor="synthetic-older",
            ),
            SimpleNamespace(
                data=[
                    SimpleNamespace(
                        item={
                            "id": "user",
                            "type": "userMessage",
                            "content": [{"type": "text", "text": "合成首条消息"}],
                        }
                    )
                ],
                next_cursor=None,
            ),
        ],
    )
    assert client.put(CONNECTION, json={"harness": "codex"}).status_code == 200
    result = client.get(f"{CONVERSATIONS}/{identifier}")
    assert result.status_code == 200
    assert result.json()["conversation"]["title"] == "合成首条 消息"
    assert result.json()["last_turn_status"] == expected_status
    assert result.json()["messages"] == [{"id": "user", "role": "user", "text": "合成首条消息"}]
    assert codex.request.await_args.args[1]["cursor"] == "synthetic-older"


def test_agent_does_not_read_or_resume_an_out_of_scope_session(client, monkeypatch):
    identifier = uuid4()
    page = SimpleNamespace(data=[project_thread(identifier, PROJECT_ROOT.parent)], next_cursor=None)
    reader = fake_reader(monkeypatch, [page, page])
    launch = Mock()
    monkeypatch.setattr(codex_harness, "AsyncCodex", launch)
    assert client.put(CONNECTION, json={"harness": "codex"}).status_code == 200
    assert client.get(f"{CONVERSATIONS}/{identifier}").status_code == 404
    assert (
        client.post(
            MESSAGES, json={"message": "合成消息", "conversation_id": str(identifier)}
        ).status_code
        == 404
    )
    assert [call.args[0] for call in reader.request.await_args_list] == [
        "thread/list",
        "thread/list",
    ]
    launch.assert_not_called()


def test_agent_sends_in_a_new_persistent_thread_and_resumes_the_same_thread(client, monkeypatch):
    identifier = uuid4()
    policy = SimpleNamespace(config=SimpleNamespace(mcp_servers={"synthetic-mcp": {}}))
    fake_reader(
        monkeypatch,
        [policy, SimpleNamespace(data=[project_thread(identifier)], next_cursor=None), policy],
    )
    turn = SimpleNamespace(
        run=AsyncMock(
            return_value=SimpleNamespace(status=TurnStatus.completed, final_response="合成回复")
        ),
    )
    thread = SimpleNamespace(id=str(identifier), turn=AsyncMock(return_value=turn))
    runtime = Mock(
        account=AsyncMock(
            return_value=SimpleNamespace(requires_openai_auth=True, account=object())
        ),
        thread_start=AsyncMock(return_value=thread),
        thread_resume=AsyncMock(return_value=thread),
    )
    context = AsyncMock()
    context.__aenter__.return_value = runtime
    launch = Mock(return_value=context)
    monkeypatch.setattr(codex_harness, "AsyncCodex", launch)

    assert client.put(CONNECTION, json={"harness": "codex"}).status_code == 200
    first = client.post(MESSAGES, json={"message": "合成首条"})
    assert first.status_code == 200
    assert first.json() == {"conversation_id": str(identifier), "reply": "合成回复"}
    second = client.post(MESSAGES, json={"message": "合成追问", "conversation_id": str(identifier)})
    assert second.status_code == 200
    assert [call.args[0] for call in thread.turn.await_args_list] == ["合成首条", "合成追问"]
    assert runtime.thread_start.await_args.kwargs["ephemeral"] is False
    assert runtime.thread_resume.await_args.args == (str(identifier),)
    overrides = launch.call_args.args[0].config_overrides
    assert "features.shell_tool=false" in overrides
    assert "mcp_servers={synthetic-mcp = {enabled = false}}" in overrides


@pytest.mark.asyncio
@pytest.mark.parametrize("disconnect", [False, True])
async def test_agent_stream_sends_text_before_completion_and_interrupts_on_disconnect(
    settings, monkeypatch, disconnect
):
    thread_id = str(uuid4())
    turn_id = str(uuid4())
    common = {"threadId": thread_id, "turnId": turn_id}
    answer = {"id": "answer", "type": "agentMessage", "phase": "final_answer", "text": ""}
    progress = {"id": "progress", "type": "agentMessage", "phase": "commentary", "text": ""}
    user = {
        "id": "question",
        "type": "userMessage",
        "content": [{"type": "text", "text": "合成提问"}],
    }
    finish = asyncio.Event()
    disconnected = asyncio.Event()

    async def stream():
        yield Notification(
            "item/completed",
            ItemCompletedNotification.model_validate({**common, "item": user, "completedAtMs": 1}),
        )
        for item in (progress, answer):
            yield Notification(
                "item/started",
                ItemStartedNotification.model_validate({**common, "item": item, "startedAtMs": 2}),
            )
            yield Notification(
                "item/agentMessage/delta",
                AgentMessageDeltaNotification.model_validate(
                    {**common, "itemId": item["id"], "delta": "### 合成增量"}
                ),
            )
        await finish.wait()
        yield Notification(
            "item/completed",
            ItemCompletedNotification.model_validate(
                {**common, "item": {**answer, "text": "### 合成完整回复"}, "completedAtMs": 3}
            ),
        )
        yield Notification(
            "turn/completed",
            TurnCompletedNotification.model_validate(
                {
                    "threadId": thread_id,
                    "turn": {"id": turn_id, "status": "completed", "items": []},
                }
            ),
        )

    fake_reader(monkeypatch, [SimpleNamespace(config=SimpleNamespace(mcp_servers={}))])
    turn = SimpleNamespace(id=turn_id, stream=stream, interrupt=AsyncMock())
    thread = SimpleNamespace(id=thread_id, turn=AsyncMock(return_value=turn))
    runtime = SimpleNamespace(
        account=AsyncMock(
            return_value=SimpleNamespace(requires_openai_auth=True, account=object())
        ),
        thread_start=AsyncMock(return_value=thread),
    )
    context = AsyncMock()
    context.__aenter__.return_value = runtime
    monkeypatch.setattr(codex_harness, "AsyncCodex", Mock(return_value=context))
    app = create_app(settings)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": STREAM,
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", b"testserver"), (b"content-type", b"application/json")],
    }
    request_body = json.dumps({"message": "合成提问"}).encode()
    events = []

    async def receive():
        nonlocal request_body
        if request_body:
            body, request_body = request_body, b""
            return {"type": "http.request", "body": body, "more_body": False}
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(event):
        if event["type"] == "http.response.start":
            assert event["status"] == 200
            assert dict(event["headers"])[b"content-type"] == b"application/jsonl"
        elif event["body"]:
            frame = json.loads(event["body"])
            events.append(frame)
            if frame["type"] == "delta":
                assert frame["message_id"] == "answer"
                if disconnect:
                    disconnected.set()
                else:
                    finish.set()

    async with asyncio.timeout(5), app.router.lifespan_context(app):
        await app.state.agent_service.configure(AgentSelection(harness="codex"))
        await app(scope, receive, send)

    assert [event["type"] for event in events] == (
        ["message", "delta"] if disconnect else ["message", "delta", "message", "completed"]
    )
    if disconnect:
        turn.interrupt.assert_awaited_once()
    else:
        assert events[-2]["message"]["text"] == "### 合成完整回复"
        assert events[-1]["conversation_id"] == thread_id
        turn.interrupt.assert_not_awaited()
    context.__aexit__.assert_awaited_once()


@pytest.mark.parametrize(
    ("resume", "profile_id", "network_access", "allowed"),
    [
        (False, ":read-only", False, True),
        (True, ":read-only", False, True),
        (True, "trendfolio-chat", False, False),
        (True, ":read-only", True, False),
    ],
)
async def test_task_requires_portable_read_only_profile_and_sends_without_an_environment(
    monkeypatch, resume, profile_id, network_access, allowed
):
    identifier = str(uuid4())
    turn_id = str(uuid4())
    thread = project_thread(identifier)
    thread.status = SimpleNamespace(root=SimpleNamespace(type="idle"))
    thread.model_provider = "openai"
    state = SimpleNamespace(
        thread=thread,
        active_profile=SimpleNamespace(id=profile_id),
        approval_policy=AskForApproval.model_validate("never"),
        sandbox=SandboxPolicy.model_validate({"type": "readOnly", "networkAccess": network_access}),
    )
    reader = SimpleNamespace(
        request=AsyncMock(
            return_value=SimpleNamespace(config=SimpleNamespace(mcp_servers={"synthetic-mcp": {}}))
        )
    )
    peer = SimpleNamespace(
        request=AsyncMock(return_value=state),
        turn_start=AsyncMock(return_value=SimpleNamespace(turn=SimpleNamespace(id=turn_id))),
    )
    harness = codex_harness.CodexHarness("synthetic-version")
    scope = "synthetic-scope"

    @asynccontextmanager
    async def read(project_directory):
        yield reader

    @asynccontextmanager
    async def task_client(config):
        assert config.experimental_api
        assert 'default_permissions=":read-only"' in config.config_overrides
        assert "features.shell_tool=false" in config.config_overrides
        assert "mcp_servers={synthetic-mcp = {enabled = false}}" in config.config_overrides
        yield peer

    monkeypatch.setattr(harness, "_read_client", read)
    monkeypatch.setattr(harness, "_task_client", task_client)
    monkeypatch.setattr(codex_harness, "_task_scope", AsyncMock(return_value=scope))

    async def execute():
        async with harness.prepare_task(
            PROJECT_ROOT, scope, identifier if resume else None
        ) as task:
            assert task.session_id == identifier
            assert await task.start("合成任务", "synthetic-request") == turn_id

    if allowed:
        await execute()
        peer.turn_start.assert_awaited_once_with(
            identifier,
            "合成任务",
            params={
                "clientUserMessageId": "synthetic-request",
                "approvalPolicy": "never",
                "permissions": ":read-only",
                "environments": [],
            },
        )
    else:
        with pytest.raises(AppError) as caught:
            await execute()
        assert caught.value.code == "AGENT_TASK_SESSION_UNAVAILABLE"
        peer.turn_start.assert_not_awaited()

    method, params = peer.request.await_args.args
    assert method == ("thread/resume" if resume else "thread/start")
    assert params["permissions"] == ":read-only"
    assert params["approvalPolicy"] == "never"
    if resume:
        assert params["threadId"] == identifier
