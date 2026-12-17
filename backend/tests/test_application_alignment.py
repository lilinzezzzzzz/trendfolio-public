"""验证应用装配、基础设施与新旧入口的边界，不使用日常数据。"""

import json
import subprocess
import sys
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.application import create_app
from app.config import BACKEND_ROOT, load_settings
from app.utils.database_lock import DatabaseInUseError, operation_lock
from migrations.operations import upgrade_database
from tests.helpers import read_config, save_config, settings_for, write_config


def test_shutdown_disposes_engine_while_database_lock_is_still_held(settings, monkeypatch):
    engine = AsyncMock()
    events = []

    async def dispose():
        with pytest.raises(DatabaseInUseError):
            with operation_lock(settings.database_path):
                pass
        events.append("disposed-under-lock")

    engine.dispose.side_effect = dispose
    monkeypatch.setattr("app.application.create_database_engine", lambda _: engine)
    monkeypatch.setattr("app.application.check_database_revision", AsyncMock())
    tasks = AsyncMock()

    async def close_tasks():
        events.append("tasks-closed")

    tasks.close.side_effect = close_tasks
    monkeypatch.setattr("app.application.AgentTaskService", lambda *_, **__: tasks)
    with TestClient(create_app(settings)):
        with pytest.raises(DatabaseInUseError):
            with operation_lock(settings.database_path):
                pass
    assert events == ["tasks-closed", "disposed-under-lock"]
    tasks.start.assert_awaited_once()
    with operation_lock(settings.database_path):
        pass


def test_applications_keep_their_own_settings_and_database(tmp_path):
    first = settings_for(tmp_path / "synthetic-first")
    second = settings_for(tmp_path / "synthetic-second")
    first.application.version = "synthetic-first-version"
    second.application.version = "synthetic-second-version"
    upgrade_database(first)
    upgrade_database(second)
    with TestClient(create_app(first)) as a, TestClient(create_app(second)) as b:
        assert a.get("/openapi.json").json()["info"]["version"] == "synthetic-first-version"
        assert b.get("/openapi.json").json()["info"]["version"] == "synthetic-second-version"
        assert (
            a.post(
                "/api/v1/research-targets", json={"symbol": "123456", "name": "合成隔离ETF"}
            ).status_code
            == 200
        )
        assert len(a.get("/api/v1/research-targets").json()) == 1
        assert b.get("/api/v1/research-targets").json() == []


def test_cli_export_has_no_runtime_side_effects(tmp_path):
    path = write_config(tmp_path)
    data = read_config(path)
    data["serve_frontend"] = True
    save_config(path, data)
    settings = load_settings(path)
    result = subprocess.run(
        [sys.executable, "-m", "entrypoints.cli", "--config", str(path), "export-openapi"],
        cwd=BACKEND_ROOT,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "/api/v1/research-targets" in json.loads(result.stdout)["paths"]
    assert not settings.data_dir.exists()
    assert not settings.logging.directory.exists()
    assert not settings.frontend_dir.exists()
