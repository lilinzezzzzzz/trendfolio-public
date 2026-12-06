"""手动研究入口、严格配置和受控网络重试；仅使用合成数据。"""

import asyncio
import subprocess
import sys
from unittest.mock import AsyncMock

import pytest

from app.composition import create_services
from app.config import get_settings, use_settings
from app.config import load_settings as load_app_settings
from app.errors import CollectionError, DomainError
from app.infrastructure import processes
from app.providers.market import MarketDataProvider
from app.services.market import MarketService
from tests.helpers import read_config, save_config
from tests.research_helpers import MONDAY


@pytest.fixture
def config_file(settings):
    return settings._source_file


@pytest.mark.parametrize(
    "old,new",
    [
        ('source = "tdx"', 'source = "unknown-paid-provider"'),
        ("max_attempts = 2", "max_attempts = 10"),
        ('deadline = "09:10"', 'deadline = "10:00"'),
        ('workflow_dir = "private/workflow"', 'workflow_dir = "exports/public"'),
    ],
)
def test_invalid_configuration_fails_closed(config_file, old, new):
    content = config_file.read_text()
    if old.startswith("workflow_dir"):
        old = next(line for line in content.splitlines() if line.startswith("workflow_dir"))
    assert old in content
    config_file.write_text(content.replace(old, new))
    with pytest.raises(ValueError):
        load_app_settings(config_file)


async def test_transient_errors_retry_but_schema_errors_do_not(study, config_file, monkeypatch):
    fetch = AsyncMock(
        side_effect=[
            CollectionError("synthetic connection", retryable=True),
            {"last_date": "2026-10-23", "source": "synthetic-test-only", "sessions": 100},
        ]
    )
    monkeypatch.setattr(MarketService, "sync_symbol", fetch)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    result = await create_services(study, get_settings()).workflow_data.sync(
        "premarket", now=MONDAY, force=True
    )
    assert not result["errors"] and len(result["diagnostics"][0]["attempts"]) == 2
    fetch = AsyncMock(side_effect=DomainError("synthetic bad schema"))
    monkeypatch.setattr(MarketService, "sync_symbol", fetch)
    failed = await create_services(study, get_settings()).workflow_data.sync(
        "premarket", now=MONDAY, force=True
    )
    assert failed["errors"]
    fetch.assert_called_once()


async def test_disabled_fallback_does_not_call_other_provider(config_file, monkeypatch):
    config_file.write_text(
        config_file.read_text().replace('fallback_source = "sina"', 'fallback_source = "none"')
    )
    with use_settings(load_app_settings(config_file)):
        monkeypatch.setattr(processes, "run_provider", AsyncMock(side_effect=TimeoutError()))
        other = AsyncMock()
        monkeypatch.setattr(MarketDataProvider, "sina_snapshot", other)
        with pytest.raises(DomainError, match="未启用备用"):
            (
                await MarketDataProvider(
                    get_settings().research.data, processes.run_provider
                ).snapshot("515880", MONDAY)
            )
        other.assert_not_called()


@pytest.mark.parametrize(
    "command", ["scheduled", "finish", "register-schedule", "automation-status"]
)
def test_removed_commands_are_rejected_before_loading_config(command, tmp_path):
    untouched = tmp_path / "removed-command"
    untouched.mkdir()
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.workflow_cli",
            "--config",
            str(untouched / "absent.toml"),
            command,
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 2
    assert "invalid choice" in result.stderr
    assert not list(untouched.iterdir())


@pytest.mark.parametrize(
    "old_setting", ["automation", "agent", "at", "enabled", "poll_interval_seconds"]
)
def test_removed_scheduling_settings_are_rejected(config_file, old_setting):
    data = read_config(config_file)
    if old_setting in {"at", "enabled"}:
        data["research"]["slots"]["premarket"][old_setting] = (
            "08:45" if old_setting == "at" else True
        )
    elif old_setting == "poll_interval_seconds":
        data["client"] = {old_setting: 30.0}
    else:
        data["research"][old_setting] = {"enabled": True}
    save_config(config_file, data)
    with pytest.raises(ValueError, match="Extra inputs"):
        load_app_settings(config_file)


def test_removed_scheduler_routes_are_not_exposed(ready):
    schema = ready.get("/openapi.json").json()
    assert not any("/automation" in path for path in schema["paths"])
    assert ready.get("/api/v1/automation/status").status_code == 404
    assert ready.get("/api/v1/automation/runs").status_code == 404
