import asyncio
from copy import deepcopy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app.application import create_app
from app.config import load_settings
from app.infra.database import create_database_engine
from migrations.operations import upgrade_database
from tests.helpers import read_config, save_config, write_config


def configuration_paths(data: dict, prefix: tuple[str, ...] = ()):
    for key, value in data.items():
        path = (*prefix, key)
        yield path
        if isinstance(value, dict):
            yield from configuration_paths(value, path)


def test_every_configuration_field_is_required(tmp_path: Path) -> None:
    path = write_config(tmp_path)
    original = read_config(path)
    for field_path in configuration_paths(original):
        incomplete = deepcopy(original)
        parent = incomplete
        for part in field_path[:-1]:
            parent = parent[part]
        del parent[field_path[-1]]
        save_config(path, incomplete)
        with pytest.raises(ValidationError) as error:
            load_settings(path)
        assert any(item["type"] == "missing" for item in error.value.errors()), field_path


@pytest.mark.parametrize(
    "section, field",
    [(None, "material_prepare_timeout_seconds"), ("database", "pool_size")],
)
def test_wrong_types_are_not_coerced_or_defaulted(
    tmp_path: Path, section: str | None, field: str
) -> None:
    path = write_config(tmp_path)
    data = read_config(path)
    target = data if section is None else data[section]
    target[field] = "123"
    save_config(path, data)
    with pytest.raises(ValidationError):
        load_settings(path)


def test_legacy_json_is_not_an_implicit_fallback(tmp_path: Path) -> None:
    (tmp_path / "app.json").write_text('{"data_dir": "wrong-directory"}')
    with pytest.raises(FileNotFoundError):
        load_settings(tmp_path / "app.toml")
    with pytest.raises(ValueError, match=".toml"):
        load_settings(tmp_path / "app.json")


@pytest.mark.parametrize("timeout", [0.0, -1.0, float("inf")])
def test_invalid_material_prepare_timeout_is_rejected(tmp_path: Path, timeout: float) -> None:
    path = write_config(tmp_path)
    data = read_config(path)
    data["material_prepare_timeout_seconds"] = timeout
    save_config(path, data)
    with pytest.raises(ValidationError):
        load_settings(path)


def test_zero_and_false_are_explicit_values_not_missing_values(tmp_path: Path) -> None:
    path = write_config(tmp_path)
    data = read_config(path)
    data["testing"].update(action_timeout_seconds=0.0, fully_parallel=False, retries=0)
    data["logging"]["request_logging"] = False
    save_config(path, data)
    settings = load_settings(path)
    assert settings.testing.action_timeout_seconds == 0
    assert settings.testing.fully_parallel is False
    assert settings.testing.retries == 0
    assert settings.logging.request_logging is False


@pytest.mark.parametrize("section", ["client", "vite"])
def test_frontend_sections_are_rejected_in_backend_toml(tmp_path: Path, section: str) -> None:
    path = write_config(tmp_path)
    data = read_config(path)
    data[section] = {}
    save_config(path, data)
    with pytest.raises(ValidationError) as error:
        load_settings(path)
    assert any(
        item["loc"] == (section,) and item["type"] == "extra_forbidden"
        for item in error.value.errors()
    )


def test_documentation_and_metadata_are_driven_by_file(tmp_path: Path) -> None:
    path = write_config(tmp_path)
    data = read_config(path)
    data["application"].update(
        title="configured-project", version="2.3.4", docs_enabled=False, redoc_enabled=False
    )
    data["serve_frontend"] = True
    frontend = tmp_path / "dist"
    frontend.mkdir()
    (frontend / "index.html").write_text("<html><body>Hello</body></html>")
    save_config(path, data)
    settings = load_settings(path)
    upgrade_database(settings)
    app = create_app(settings)
    assert app.openapi()["info"] == {"title": "configured-project", "version": "2.3.4"}
    assert "ClientSettings" not in app.openapi()["components"]["schemas"]
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/docs", headers={"accept": "text/html"}).status_code == 404
        assert client.get("/api/v1/health").json()["version"] == "2.3.4"


@pytest.mark.anyio
async def test_journal_and_durability_are_driven_by_file(tmp_path: Path) -> None:
    path = write_config(tmp_path)
    data = read_config(path)
    data["database"].update(journal_mode="DELETE", synchronous="EXTRA")
    save_config(path, data)
    settings = load_settings(path)
    await asyncio.to_thread(upgrade_database, settings)
    engine = create_database_engine(settings)
    try:
        async with engine.connect() as connection:
            assert (await connection.exec_driver_sql("PRAGMA journal_mode")).scalar() == "delete"
            assert (await connection.exec_driver_sql("PRAGMA synchronous")).scalar() == 3
    finally:
        await engine.dispose()


@pytest.mark.anyio
async def test_pool_limits_are_driven_by_file(tmp_path: Path) -> None:
    path = write_config(tmp_path)
    data = read_config(path)
    data["database"].update(pool_size=2, max_overflow=0, pool_timeout_seconds=0.05)
    save_config(path, data)
    settings = load_settings(path)
    await asyncio.to_thread(upgrade_database, settings)
    engine = create_database_engine(settings)
    try:
        async with engine.connect(), engine.connect():
            with pytest.raises(PoolTimeoutError):
                await engine.connect()
    finally:
        await engine.dispose()


def test_public_output_cannot_contain_private_storage(tmp_path: Path) -> None:
    path = write_config(tmp_path)
    data = read_config(path)
    data["frontend_dir"] = data["data_dir"]
    save_config(path, data)
    with pytest.raises(ValidationError, match="private data"):
        load_settings(path)


def test_public_output_cannot_be_nested_in_private_storage(tmp_path: Path) -> None:
    path = write_config(tmp_path)
    data = read_config(path)
    data["frontend_dir"] = str(Path(data["data_dir"]) / "public")
    save_config(path, data)
    with pytest.raises(ValidationError, match="private data"):
        load_settings(path)
