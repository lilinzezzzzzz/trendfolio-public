"""工程目录及应用启动资源责任；服务契约位于 test_service_contract。"""

import os
import subprocess
import sys
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.application import create_app
from app.config import BACKEND_ROOT, PROJECT_ROOT, load_settings
from app.utils.database_lock import operation_lock
from tests.helpers import read_config, save_config, write_config


def test_only_root_service_shell_is_present():
    root_script = PROJECT_ROOT / "entrypoints/service.sh"
    old_script = PROJECT_ROOT / "backend/entrypoints/service.sh"
    assert root_script.is_file() and not root_script.is_symlink()
    assert os.access(root_script, os.X_OK)
    assert not old_script.exists() and not old_script.is_symlink()
    assert not (PROJECT_ROOT / "entrypoints/__init__.py").exists()
    assert (PROJECT_ROOT / "backend/entrypoints/api.py").is_file()
    assert not (PROJECT_ROOT / "backend/entrypoints/service.py").exists()
    assert not (PROJECT_ROOT / "backend/entrypoints/service_control.py").exists()


def test_native_api_entrypoint_import_does_not_create_runtime_resources(tmp_path):
    path = write_config(tmp_path, serve_frontend=True)
    settings = load_settings(path)
    result = subprocess.run(
        [sys.executable, "-c", "from entrypoints.api import app; print(app.title)"],
        cwd=BACKEND_ROOT,
        env={**os.environ, "APP_CONFIG_FILE": str(path)},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert settings.application.title in result.stdout
    assert not settings.data_dir.exists()
    assert not settings.frontend_dir.exists()
    assert not settings.logging.directory.exists()


def test_startup_failure_disposes_engine_and_releases_database_lock(settings, monkeypatch):
    engine = AsyncMock()
    monkeypatch.setattr("app.application.create_database_engine", lambda _: engine)
    monkeypatch.setattr(
        "app.application.check_database_revision",
        AsyncMock(side_effect=RuntimeError("synthetic revision failure")),
    )
    with pytest.raises(RuntimeError, match="synthetic revision failure"):
        with TestClient(create_app(settings)):
            pass
    engine.dispose.assert_awaited_once()
    with operation_lock(settings.database_path):
        pass


@pytest.mark.parametrize(
    "directory",
    [
        "entrypoints",
        "backend/entrypoints",
        "backend/app/infrastructure",
        "backend/app/infrastructure/http",
        "frontend/scripts",
        "strategies/trend-forecast",
        "strategies/volume-price",
    ],
)
def test_source_entrypoints_cannot_be_used_as_public_output(tmp_path, directory):
    path = write_config(tmp_path)
    data = read_config(path)
    data["frontend_dir"] = str(PROJECT_ROOT / directory)
    data["frontend_clean_output"] = False
    save_config(path, data)
    with pytest.raises(ValidationError, match="project source"):
        load_settings(path)
