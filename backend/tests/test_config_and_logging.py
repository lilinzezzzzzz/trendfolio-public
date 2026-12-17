import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from loguru import logger
from pydantic import ValidationError

from app.application import create_app
from app.config import PROJECT_ROOT, load_settings
from app.infrastructure.logging import configure_logging
from tests.helpers import read_config, save_config, write_config


def test_environment_and_dotenv_do_not_override_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = write_config(tmp_path)
    (tmp_path / ".env").write_text("APP_DATA_DIR=/not-the-configured-directory\n")
    monkeypatch.setenv("APP_DATA_DIR", "/not-the-configured-directory")
    monkeypatch.setenv("APP_SERVE_FRONTEND", "true")
    monkeypatch.setenv("WEB_CONCURRENCY", "8")
    settings = load_settings(config)
    assert settings.data_dir == tmp_path / "data"
    assert settings.serve_frontend is False


def test_all_paths_are_root_relative_and_database_filename_is_configurable(tmp_path: Path) -> None:
    config = write_config(tmp_path, data_dir="data/custom", database_filename="custom.db")
    raw = read_config(config)
    raw["logging"]["directory"] = "logs/custom"
    save_config(config, raw)
    settings = load_settings(config)
    assert settings.database_path == PROJECT_ROOT / "data/custom/custom.db"
    assert settings.logging.directory == PROJECT_ROOT / "logs/custom"


@pytest.mark.parametrize("change", ["unknown", "workers", "filename", "missing"])
def test_invalid_or_missing_configuration_fails(tmp_path: Path, change: str) -> None:
    config = write_config(tmp_path)
    raw = read_config(config)
    if change == "unknown":
        raw["typo"] = True
    elif change == "workers":
        raw["server"] = {"workers": 2}
    elif change == "filename":
        raw["database_filename"] = "../other.db"
    else:
        del raw["data_dir"]
    save_config(config, raw)
    with pytest.raises(ValidationError):
        load_settings(config)


def test_missing_config_has_no_environment_fallback(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_settings(tmp_path / "missing.toml")


def test_loguru_file_and_uvicorn_bridge_do_not_duplicate(settings) -> None:
    configure_logging(settings.logging)
    configure_logging(settings.logging)
    logger.bind(request_id="request-probe").info("loguru-probe")
    logging.getLogger("uvicorn.error").info("uvicorn-probe")
    contents = (settings.logging.directory / settings.logging.filename).read_text()
    assert contents.count("loguru-probe") == 1
    assert contents.count("uvicorn-probe") == 1
    assert "request-probe" in contents


def test_request_id_is_written_to_loguru_file(settings) -> None:
    with TestClient(create_app(settings), base_url="http://127.0.0.1") as client:
        response = client.get("/api/health")
    contents = (settings.logging.directory / settings.logging.filename).read_text()
    assert response.headers["x-request-id"] in contents
    assert "GET /api/health 200" in contents


def test_error_log_inherits_request_id_without_bind(settings) -> None:
    application = create_app(settings)

    @application.get("/api/synthetic-error")
    async def synthetic_error() -> None:
        raise RuntimeError("synthetic-test-only failure")

    with TestClient(
        application, base_url="http://127.0.0.1", raise_server_exceptions=False
    ) as client:
        response = client.get("/api/synthetic-error")
    contents = (settings.logging.directory / settings.logging.filename).read_text()
    error_lines = [line for line in contents.splitlines() if "Unhandled request error" in line]
    assert response.status_code == 500
    assert len(error_lines) == 1
    assert response.headers["x-request-id"] in error_lines[0]
