import ipaddress
import os
import re
import tomllib
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Final, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PrivateAttr,
    SecretStr,
    field_validator,
    model_validator,
)

from app.research_settings import ResearchSettings
from app.utils.lazy_proxy import lazy_proxy
from app.utils.path_safety import path_is_relative_to, validate_runtime_paths

SHANGHAI = ZoneInfo("Asia/Shanghai")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = PROJECT_ROOT / "backend"
CONFIG_FILE = PROJECT_ROOT / "configs" / "app.toml"


def resolve_project_path(value: str | Path) -> Path:
    if not isinstance(value, (str, Path)):
        raise ValueError("Expected a path string")
    path = Path(value)
    return (PROJECT_ROOT / path).resolve() if not path.is_absolute() else path.resolve()


def validate_filename(value: str) -> str:
    if not value or value in (".", "..") or Path(value).name != value or "\\" in value:
        raise ValueError("Expected a filename without directory components")
    return value


ProjectPath = Annotated[Path, BeforeValidator(resolve_project_path)]
Filename = Annotated[str, AfterValidator(validate_filename)]


class ConfigSection(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )


class ApplicationSettings(ConfigSection):
    title: str = Field(min_length=1)
    version: str = Field(min_length=1)
    docs_enabled: bool
    redoc_enabled: bool
    openapi_enabled: bool
    docs_path: str = Field(pattern=r"^/")
    redoc_path: str = Field(pattern=r"^/")
    openapi_path: str = Field(pattern=r"^/")


_HOSTNAME_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_INVALID_SERVICE_HOST = (
    "service.host must be an RFC 1123 hostname or IP literal without port, brackets, or zone ID"
)


class ServiceSettings(ConfigSection):
    host: str = Field(min_length=1)
    port: int = Field(ge=1, le=65535)
    startup_timeout_seconds: float = Field(gt=0)
    stop_timeout_seconds: float = Field(gt=0)

    @field_validator("host")
    @classmethod
    def validate_host(cls, value: str) -> str:
        if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value) or any(
            ch in "/@?#[]%" for ch in value
        ):
            raise ValueError(_INVALID_SERVICE_HOST)
        try:
            ip = ipaddress.ip_address(value)
        except ValueError:
            pass
        else:
            return ip.compressed

        if ":" in value or len(value) > 253 or value.startswith(".") or value.endswith("."):
            raise ValueError(_INVALID_SERVICE_HOST)
        labels = value.split(".")
        if all(label.isdigit() for label in labels) or not all(
            _HOSTNAME_LABEL.fullmatch(label) for label in labels
        ):
            raise ValueError(_INVALID_SERVICE_HOST)
        return value.lower()

    @property
    def health_url(self) -> str:
        try:
            ip = ipaddress.ip_address(self.host)
        except ValueError:
            health_host = self.host
        else:
            if ip.is_unspecified:
                health_host = "127.0.0.1" if ip.version == 4 else "[::1]"
            elif ip.version == 6:
                health_host = f"[{ip.compressed}]"
            else:
                health_host = ip.compressed
        return f"http://{health_host}:{self.port}"


class DatabaseSettings(ConfigSection):
    journal_mode: Literal["WAL", "DELETE"]
    synchronous: Literal["NORMAL", "FULL", "EXTRA"]
    pool_size: int = Field(gt=0)
    max_overflow: int = Field(ge=0)
    pool_timeout_seconds: float = Field(gt=0)


class LoggingSettings(ConfigSection):
    directory: ProjectPath
    filename: Filename
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
    rotation: str
    retention_days: int = Field(ge=0)
    compression: Literal["none", "gz", "zip"]
    format: str = Field(min_length=1)
    serialize: bool
    console: bool
    request_logging: bool

    @property
    def retention(self) -> timedelta | None:
        return None if self.retention_days == 0 else timedelta(days=self.retention_days)


class TestingSettings(ConfigSection):
    temporary_directory: ProjectPath
    host: str
    termination_grace_seconds: float = Field(gt=0)
    command_timeout_seconds: float = Field(gt=0)
    keep_artifacts: bool
    browser: Literal["chromium", "firefox", "webkit"]
    viewport_width: int = Field(gt=0)
    viewport_height: int = Field(gt=0)
    mobile_width: int = Field(gt=0)
    mobile_height: int = Field(gt=0)
    workers: int = Field(gt=0)
    retries: int = Field(ge=0)
    test_timeout_seconds: float = Field(gt=0)
    expect_timeout_seconds: float = Field(gt=0)
    action_timeout_seconds: float = Field(ge=0)
    navigation_timeout_seconds: float = Field(gt=0)
    trace: Literal["off", "on", "retain-on-failure", "on-first-retry"]
    screenshot: Literal["off", "on", "only-on-failure"]
    fully_parallel: bool
    reporter: Literal["list", "dot", "line"]


class SecuritySettings(ConfigSection):
    api_token: SecretStr


class Settings(ConfigSection):
    _source_file: Path | None = PrivateAttr(default=None)
    research: ResearchSettings
    agent_tasks_enabled: bool = False
    agent_target_research_enabled: bool = False
    agent_task_codex_version: str | None = Field(default=None, min_length=1)
    security: SecuritySettings
    data_dir: ProjectPath
    database_filename: Filename
    backup_directory: ProjectPath
    frontend_dir: ProjectPath
    serve_frontend: bool
    frontend_clean_output: bool
    sqlite_timeout_seconds: float = Field(gt=0, le=60)
    material_prepare_timeout_seconds: float = Field(gt=0)
    allowed_hosts: list[str]
    allowed_origins: list[str]
    application: ApplicationSettings
    service: ServiceSettings
    database: DatabaseSettings
    logging: LoggingSettings
    testing: TestingSettings

    @model_validator(mode="after")
    def check_configuration_relationships(self) -> Self:
        credentials = self.research.data.sources.hithink.credentials_path()
        if path_is_relative_to(credentials, self.frontend_dir):
            raise ValueError("同花顺 credentials_file 不能位于前端公开目录内")
        if not self.application.openapi_enabled and (
            self.application.docs_enabled or self.application.redoc_enabled
        ):
            raise ValueError("Interactive documentation requires openapi_enabled=true")
        validate_runtime_paths(
            PROJECT_ROOT,
            frontend_dir=self.frontend_dir,
            frontend_clean_output=self.frontend_clean_output,
            data_dir=self.data_dir,
            backup_directory=self.backup_directory,
            logging_directory=self.logging.directory,
            temporary_directory=self.testing.temporary_directory,
            database_filename=self.database_filename,
            logging_filename=self.logging.filename,
            extra_private_paths={
                "research.storage.workflow_dir": self.research.storage.workflow_dir
            },
        )
        return self

    @property
    def target_research_submission_enabled(self) -> bool:
        return self.agent_tasks_enabled and self.agent_target_research_enabled

    @property
    def database_path(self) -> Path:
        return self.data_dir / self.database_filename

    @property
    def source_file(self) -> Path:
        if self._source_file is None:
            raise ValueError(
                "Service startup requires settings loaded from an explicit TOML document"
            )
        return self._source_file


def load_settings(config_file: str | Path) -> Settings:
    """读取完整显式 TOML，不合并配置或从环境补充字段。"""
    path = resolve_project_path(config_file)
    if path.suffix != ".toml":
        raise ValueError("Application configuration must be a .toml file")
    configuration = Settings.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    if path_is_relative_to(path, configuration.frontend_dir):
        raise ValueError("Configuration file must not be inside the public frontend directory")
    configuration._source_file = path
    return configuration


_ACTIVE_SETTINGS: ContextVar[Settings | None] = ContextVar("trendfolio_settings", default=None)
_settings: Settings | None = None


def get_settings() -> Settings:
    """优先使用当前作用域；默认配置首次读取后缓存，环境只选择完整文件。"""
    current = _ACTIVE_SETTINGS.get()
    if current is not None:
        return current
    global _settings
    if _settings is None:
        _settings = load_settings(os.environ.get("APP_CONFIG_FILE", CONFIG_FILE))
    return _settings


def bind_settings(configuration: Settings | None) -> Settings | None:
    """绑定进程默认真实配置并返回旧缓存；None 恢复尚未加载的状态。"""
    if configuration is not None and not isinstance(configuration, Settings):
        raise TypeError("Configuration binding requires a real Settings instance or None")
    global _settings
    previous = _settings
    _settings = configuration
    return previous


settings: Final[Settings] = lazy_proxy(get_settings)


@contextmanager
def use_settings(configuration: Settings) -> Generator[None]:
    """临时覆盖请求或 CLI 配置，退出恢复，不改变进程默认缓存。"""
    if not isinstance(configuration, Settings):
        raise TypeError("Configuration scope requires a real Settings instance")
    token = _ACTIVE_SETTINGS.set(configuration)
    try:
        yield
    finally:
        _ACTIVE_SETTINGS.reset(token)
