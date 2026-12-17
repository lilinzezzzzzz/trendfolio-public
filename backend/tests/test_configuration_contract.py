import asyncio
import json
import os
import shutil
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app import config as app_config
from app.application import create_app
from app.config import CONFIG_FILE, PROJECT_ROOT, load_settings
from app.infrastructure.database import create_database_engine
from maintenance.dev_config import prepare_dev_config
from maintenance.doctor import run_doctor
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
        assert client.get("/api/health").json() == {"status": "ok", "database": "ok"}
        assert client.get("/api/v1/health").status_code == 404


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


@pytest.mark.parametrize("location", ["absolute", "home", "symlink", "case"])
def test_reject_public_credential_paths(tmp_path: Path, monkeypatch, location: str) -> None:
    path = write_config(tmp_path, serve_frontend=True)
    data = read_config(path)
    public = Path(data["frontend_dir"])
    public.mkdir()
    credential = public / "app.credentials.toml"
    credential.write_text('[hithink]\napi_key = "synthetic-key"\n')
    configured = str(credential)
    if location == "home":
        monkeypatch.setenv("HOME", str(tmp_path))
        configured = "~/dist/app.credentials.toml"
    elif location == "symlink":
        alias = tmp_path / "alias.toml"
        alias.symlink_to(credential)
        configured = str(alias)
    elif location == "case":
        configured = str(tmp_path / "DIST" / credential.name)
    data["research"]["data"]["sources"]["hithink"]["credentials_file"] = configured
    save_config(path, data)
    with pytest.raises(ValidationError, match="credentials_file"):
        load_settings(path)


@pytest.mark.parametrize(
    "module,command",
    [("app.workflow_cli", "config"), ("entrypoints.cli", "export-service-settings")],
)
@pytest.mark.parametrize("credentials_only", [False, True])
def test_cli_configuration_errors_hide_secret_inputs(
    tmp_path: Path, module: str, command: str, credentials_only: bool
) -> None:
    marker = "synthetic-key-must-stay-private"
    path = write_config(tmp_path)
    if credentials_only:
        path = tmp_path / "app.credentials.toml"
        save_config(path, {"hithink": {"api_key": marker}})
    else:
        data = read_config(path)
        data["research"]["data"]["sources"]["hithink"]["api_key"] = marker
        save_config(path, data)
    result = subprocess.run(
        [sys.executable, "-m", module, "--config", str(path), command],
        cwd=PROJECT_ROOT / "backend",
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode != 0
    assert "hithink" in result.stderr
    assert marker not in result.stdout + result.stderr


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


@pytest.mark.parametrize(
    ("raw_host", "expected_host", "expected_health_url"),
    [
        ("127.0.0.1", "127.0.0.1", "http://127.0.0.1:8000"),
        ("localhost", "localhost", "http://localhost:8000"),
        ("LOCALHOST", "localhost", "http://localhost:8000"),
        ("my-host.local", "my-host.local", "http://my-host.local:8000"),
        ("::1", "::1", "http://[::1]:8000"),
        ("0:0:0:0:0:0:0:1", "::1", "http://[::1]:8000"),
        ("0.0.0.0", "0.0.0.0", "http://127.0.0.1:8000"),
        ("::", "::", "http://[::1]:8000"),
        ("0:0:0:0:0:0:0:0", "::", "http://[::1]:8000"),
    ],
)
def test_valid_service_hosts_are_accepted_and_normalized(
    tmp_path: Path, raw_host: str, expected_host: str, expected_health_url: str
) -> None:
    path = write_config(tmp_path)
    data = read_config(path)
    data["service"]["host"] = raw_host
    save_config(path, data)
    loaded = load_settings(path)
    assert loaded.service.host == expected_host
    assert loaded.service.health_url == expected_health_url


@pytest.mark.parametrize(
    "host",
    [
        "",
        "127.0.0.1:8000",
        "[::1]",
        "fe80::1%lo0",
        "bad;host",
        "-badhost",
        "bad-.local",
        "a..b",
        ".local",
        "127.0.0.999",
        "127.0.0.1 ",
        "http://127.0.0.1",
        "not:an:ipv6",
    ],
)
def test_invalid_service_hosts_are_rejected(tmp_path: Path, host: str) -> None:
    path = write_config(tmp_path)
    data = read_config(path)
    data["service"]["host"] = host
    save_config(path, data)
    with pytest.raises(ValidationError):
        load_settings(path)


@pytest.mark.parametrize("port", [0, 65536, "8000", True])
def test_invalid_service_ports_are_rejected(tmp_path: Path, port: object) -> None:
    path = write_config(tmp_path)
    data = read_config(path)
    data["service"]["port"] = port
    save_config(path, data)
    with pytest.raises(ValidationError):
        load_settings(path)


def test_prepare_dev_config_preserves_comments_and_validates_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    (project / "configs").mkdir(parents=True)
    source = project / "configs/app.toml"
    source.write_text(CONFIG_FILE.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(app_config, "PROJECT_ROOT", project)
    loaded = load_settings(source)
    with app_config.use_settings(loaded):
        generated = prepare_dev_config()
        assert generated == (project / "configs/app.dev.local.toml").resolve()
        text = generated.read_text(encoding="utf-8")
        assert "# 必填应用配置字段均须显式提供" in text
        assert "serve_frontend = false" in text
        dev_settings = load_settings(generated)
        assert dev_settings.serve_frontend is False
        assert dev_settings.service.model_dump() == loaded.service.model_dump()

        for bad_target in (
            Path("configs/app.dev.toml"),
            Path("app.dev.local.toml"),
            source,
            Path("frontend/dist/app.local.toml"),
            Path(".run/app.local.toml"),
        ):
            with pytest.raises(ValueError):
                prepare_dev_config(bad_target)

    cli_output = project / "configs/custom.local.toml"
    cli_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "entrypoints.cli",
            "--config",
            str(CONFIG_FILE),
            "prepare-dev-config",
            "--output",
            str(cli_output),
        ],
        cwd=PROJECT_ROOT / "backend",
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    assert Path(cli_result.stdout.strip()) == cli_output.resolve()
    assert load_settings(cli_output).serve_frontend is False


def _install_toolchain_stubs(directory: Path, *, node: str | None, pnpm: str | None) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for name, version in (("node", node), ("pnpm", pnpm)):
        stub = directory / name
        if version is None:
            stub.write_text("#!/bin/sh\nexit 127\n", encoding="utf-8")
        else:
            stub.write_text(f"#!/bin/sh\nprintf '%s\\n' '{version}'\n", encoding="utf-8")
        stub.chmod(0o755)
    return directory


def test_doctor_reports_pass_and_detects_vite_or_tool_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "doctor-project"
    (project / "configs").mkdir(parents=True)
    (project / "backend").mkdir()
    (project / "frontend/configs").mkdir(parents=True)
    shutil.copy2(PROJECT_ROOT / ".nvmrc", project / ".nvmrc")
    shutil.copy2(PROJECT_ROOT / "backend/.python-version", project / "backend/.python-version")
    shutil.copy2(PROJECT_ROOT / "frontend/package.json", project / "frontend/package.json")
    shutil.copy2(
        PROJECT_ROOT / "frontend/configs/vite.toml", project / "frontend/configs/vite.toml"
    )
    (project / "configs/app.toml").write_text(
        CONFIG_FILE.read_text(encoding="utf-8"), encoding="utf-8"
    )
    declared_node = (PROJECT_ROOT / ".nvmrc").read_text(encoding="utf-8").strip()
    declared_pnpm = json.loads(
        (PROJECT_ROOT / "frontend/package.json").read_text(encoding="utf-8")
    )["packageManager"].removeprefix("pnpm@")
    good_tools = _install_toolchain_stubs(
        tmp_path / "good-tools", node=f"v{declared_node}", pnpm=declared_pnpm
    )
    base_path = os.environ["PATH"]
    monkeypatch.setenv("PATH", f"{good_tools}{os.pathsep}{base_path}")
    monkeypatch.setattr(app_config, "PROJECT_ROOT", project)

    with app_config.use_settings(load_settings(project / "configs/app.toml")):
        results = {item.name: item for item in run_doctor()}
    assert set(results) == {
        "application-config",
        "python-runtime",
        "sqlite-library",
        "system-tools",
        "frontend-toolchain",
        "vite-config",
    }
    assert all(item.ok for item in results.values()), results
    assert not (project / ".data").exists()
    assert not (project / ".run").exists()
    assert not (project / "logs").exists()
    assert not (project / "configs/app.dev.local.toml").exists()

    # 1) health_url 主机不在 allowed_hosts 中
    blocked_health = write_config(tmp_path / "blocked-health")
    blocked_data = read_config(blocked_health)
    blocked_data["allowed_hosts"] = ["localhost"]
    save_config(blocked_health, blocked_data)
    with app_config.use_settings(load_settings(blocked_health)):
        blocked_results = {item.name: item for item in run_doctor()}
    assert blocked_results["application-config"].ok is False
    assert "allowed_hosts" in blocked_results["application-config"].detail

    # 2) Vite proxy_target 端口与 service.port 不一致
    mismatch_config = write_config(tmp_path / "mismatch")
    mismatch_data = read_config(mismatch_config)
    mismatch_data["service"]["port"] = 19999
    save_config(mismatch_config, mismatch_data)
    with app_config.use_settings(load_settings(mismatch_config)):
        mismatch_results = {item.name: item for item in run_doctor()}
    assert mismatch_results["vite-config"].ok is False
    assert "service.port" in mismatch_results["vite-config"].detail

    # 3) service.host 与 vite.toml proxy_target 主机不可达（例如 ::1 vs 127.0.0.1）
    ipv6_config = write_config(tmp_path / "ipv6-mismatch")
    ipv6_data = read_config(ipv6_config)
    ipv6_data["service"]["host"] = "::1"
    ipv6_data["allowed_hosts"] = ["127.0.0.1", "localhost", "::1"]
    save_config(ipv6_config, ipv6_data)
    with app_config.use_settings(load_settings(ipv6_config)):
        ipv6_results = {item.name: item for item in run_doctor()}
    assert ipv6_results["application-config"].ok is True
    assert ipv6_results["vite-config"].ok is False
    assert "incompatible" in ipv6_results["vite-config"].detail

    # 4) allowed_origins 缺少 Vite origin
    origin_config = write_config(tmp_path / "missing-origin")
    origin_data = read_config(origin_config)
    origin_data["allowed_origins"] = ["http://127.0.0.1:8000"]
    save_config(origin_config, origin_data)
    with app_config.use_settings(load_settings(origin_config)):
        origin_results = {item.name: item for item in run_doctor()}
    assert origin_results["vite-config"].ok is False
    assert "allowed_origins" in origin_results["vite-config"].detail

    # 5) vite.toml 非法 proxy_target（:0、越界端口、未闭合 IPv6、空白与反斜杠）返回 FAIL
    vite_path = project / "frontend/configs/vite.toml"
    original_vite = vite_path.read_text(encoding="utf-8")
    try:
        for bad_target in (
            "http://127.0.0.1:0",
            "http://127.0.0.1:65536",
            "http://[::1:8000",
            "http://127.0.0.1:8000 ",
            "http://127.0.0.1:8000\\\\api",
        ):
            vite_path.write_text(
                original_vite.replace(
                    'proxy_target = "http://127.0.0.1:8000"',
                    f'proxy_target = "{bad_target}"',
                ),
                encoding="utf-8",
            )
            with app_config.use_settings(load_settings(project / "configs/app.toml")):
                bad_results = {item.name: item for item in run_doctor()}
            assert bad_results["vite-config"].ok is False, bad_target
            assert "Invalid proxy_target" in bad_results["vite-config"].detail, bad_target
    finally:
        vite_path.write_text(original_vite, encoding="utf-8")
