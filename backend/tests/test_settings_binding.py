"""配置代理、进程缓存与请求作用域边界；只使用合成配置。"""

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from app import config
from app.config import BACKEND_ROOT
from app.config import settings as imported_settings
from tests.helpers import settings_for


def test_import_and_repr_do_not_load_configuration(tmp_path: Path) -> None:
    missing = tmp_path / "missing.toml"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from app.config import settings; print(repr(settings))",
        ],
        cwd=BACKEND_ROOT,
        env={**os.environ, "APP_CONFIG_FILE": str(missing)},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "<_LazyProxy>"
    assert not missing.exists()


def test_first_attribute_read_loads_selected_file_once_and_caches_real_object(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    selected = settings_for(tmp_path / "selected")
    selected.application.version = "synthetic-selected"
    loader = Mock(return_value=selected)
    monkeypatch.setattr(config, "load_settings", loader)
    monkeypatch.setenv("APP_CONFIG_FILE", str(selected.source_file))
    config.bind_settings(None)
    assert repr(imported_settings) == "<_LazyProxy>"
    loader.assert_not_called()
    assert imported_settings.application.version == "synthetic-selected"
    assert config.get_settings() is selected
    monkeypatch.setenv("APP_CONFIG_FILE", str(tmp_path / "other.toml"))
    assert imported_settings.serve_frontend is False
    loader.assert_called_once_with(str(selected.source_file))


def test_default_file_and_failed_load_do_not_fabricate_or_cache_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("APP_CONFIG_FILE", raising=False)
    failure = FileNotFoundError("synthetic missing configuration")
    loader = Mock(side_effect=failure)
    monkeypatch.setattr(config, "load_settings", loader)
    config.bind_settings(None)
    for _ in range(2):
        with pytest.raises(FileNotFoundError) as raised:
            _ = imported_settings.application
        assert raised.value is failure
    assert loader.call_count == 2
    loader.assert_called_with(config.CONFIG_FILE)
    assert config.bind_settings(None) is None


def test_rebinding_preserves_imported_proxy_and_restores_unloaded_state(
    configured_settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    replacement = settings_for(tmp_path / "replacement")
    loader = Mock(side_effect=AssertionError("Binding must not load configuration"))
    monkeypatch.setattr(config, "load_settings", loader)
    identity = config.settings
    assert config.bind_settings(replacement) is configured_settings
    assert imported_settings is identity
    assert imported_settings.database_path == replacement.database_path
    assert config.get_settings() is replacement
    assert isinstance(config.get_settings(), config.Settings)
    assert config.bind_settings(None) is replacement
    assert config.bind_settings(configured_settings) is None
    assert config.get_settings() is configured_settings
    loader.assert_not_called()


def test_binding_and_scope_reject_proxy_and_unvalidated_values(configured_settings) -> None:
    for invalid in (imported_settings, {}, "settings.toml"):
        with pytest.raises(TypeError, match="real Settings"):
            config.bind_settings(invalid)
        with pytest.raises(TypeError, match="real Settings"):
            with config.use_settings(invalid):
                pass
        assert config.get_settings() is configured_settings


def test_explicit_loader_does_not_read_or_replace_cached_binding(
    configured_settings, tmp_path: Path
) -> None:
    candidate = settings_for(tmp_path / "explicit")
    assert candidate is not configured_settings
    assert config.get_settings() is configured_settings
    assert imported_settings.source_file == configured_settings.source_file
    with pytest.raises(FileNotFoundError):
        config.load_settings(tmp_path / "missing.toml")
    assert config.get_settings() is configured_settings


def test_nested_scopes_resolve_proxy_and_restore_after_failure(configured_settings) -> None:
    first = configured_settings.model_copy(deep=True)
    second = configured_settings.model_copy(deep=True)
    first.application.version = "synthetic-first"
    second.application.version = "synthetic-second"
    with config.use_settings(first):
        assert imported_settings.application.version == "synthetic-first"
        with pytest.raises(RuntimeError, match="synthetic"):
            with config.use_settings(second):
                assert imported_settings.application.version == "synthetic-second"
                raise RuntimeError("synthetic scope failure")
        assert config.get_settings() is first
    assert config.get_settings() is configured_settings


@pytest.mark.anyio
async def test_concurrent_scopes_do_not_replace_each_other_or_default(configured_settings) -> None:
    first = configured_settings.model_copy(deep=True)
    second = configured_settings.model_copy(deep=True)
    first.application.version = "synthetic-first"
    second.application.version = "synthetic-second"
    entered = 0
    both_entered = asyncio.Event()

    async def read_scoped(configuration: config.Settings) -> str:
        nonlocal entered
        with config.use_settings(configuration):
            entered += 1
            if entered == 2:
                both_entered.set()
            await both_entered.wait()
            return imported_settings.application.version

    assert await asyncio.gather(read_scoped(first), read_scoped(second)) == [
        "synthetic-first",
        "synthetic-second",
    ]
    assert config.get_settings() is configured_settings
