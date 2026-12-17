import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from openai_codex.types import TurnStatus

from app.errors import AppError
from app.schemas.chat import ChatMessage
from app.services.chat import ChatService


@pytest.fixture
def codex(monkeypatch):
    runtime = Mock()
    runtime.account = AsyncMock(return_value=SimpleNamespace(account=object()))
    runtime.close = AsyncMock()
    turn = SimpleNamespace(
        run=AsyncMock(
            return_value=SimpleNamespace(
                status=TurnStatus.completed, final_response="合成 Codex 回复"
            )
        ),
        interrupt=AsyncMock(),
    )
    thread = SimpleNamespace(turn=AsyncMock(return_value=turn))
    runtime.thread_start = AsyncMock(return_value=thread)
    launch = Mock(return_value=runtime)
    monkeypatch.setattr("app.infrastructure.agents.temporary.AsyncCodex", launch)
    return launch, runtime, thread, turn


def test_chat_uses_the_same_codex_thread_for_followups(client, codex):
    launch, runtime, thread, _ = codex
    path = "/api/v1/chat/messages"
    assert client.post(path, json={"message": " "}).status_code == 422
    stale = client.post(path, json={"message": "合成消息", "conversation_id": str(uuid4())})
    assert stale.json()["code"] == "CHAT_EXPIRED"
    launch.assert_not_called()

    first = client.post(path, json={"message": " 合成首条消息 "})
    assert first.status_code == 200
    chat_id = first.json()["conversation_id"]
    followup = client.post(path, json={"message": "合成追问", "conversation_id": chat_id})
    assert followup.json() == first.json()
    assert [call.args[0] for call in thread.turn.await_args_list] == ["合成首条消息", "合成追问"]
    runtime.thread_start.assert_awaited_once()
    assert runtime.thread_start.await_args.kwargs["ephemeral"] is True
    config = launch.call_args.args[0]
    assert Path(config.env["CODEX_HOME"]).parent == client.app.state.settings.database_path.parent

    second = client.post(path, json={"message": "合成新对话"})
    assert second.status_code == 200
    assert second.json()["conversation_id"] != chat_id
    runtime.close.assert_awaited_once()


def test_chat_missing_login_does_not_send_a_message(client, codex):
    _, runtime, thread, _ = codex
    runtime.account.return_value = SimpleNamespace(account=None)
    response = client.post("/api/v1/chat/messages", json={"message": "合成登录探测"})
    assert response.status_code == 503
    assert response.json()["code"] == "CODEX_LOGIN_REQUIRED"
    thread.turn.assert_not_awaited()
    runtime.close.assert_awaited_once()


async def test_chat_timeout_interrupts_and_closes_the_codex_session(tmp_path, monkeypatch, codex):
    _, runtime, _, turn = codex
    unavailable = asyncio.Event()
    turn.run.side_effect = unavailable.wait
    monkeypatch.setattr("app.services.chat.TURN_TIMEOUT_SECONDS", 0.05)
    service = ChatService(tmp_path / "codex")
    with pytest.raises(AppError) as raised:
        await service.send(ChatMessage(message="合成超时测试"))
    assert raised.value.code == "CHAT_TIMEOUT"
    turn.interrupt.assert_awaited_once()
    runtime.close.assert_awaited_once()
