import tomllib
from pathlib import Path

import tomli_w

from app.config import CONFIG_FILE, Settings, load_settings


def read_config(path: Path = CONFIG_FILE) -> dict:
    with path.open("rb") as handle:
        return tomllib.load(handle)


def save_config(path: Path, data: dict) -> None:
    path.write_text(tomli_w.dumps(data))


def write_config(directory: Path, **overrides: object) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    data = read_config()
    data.update(
        data_dir=str(directory / "data"),
        frontend_dir=str(directory / "dist"),
        serve_frontend=False,
        frontend_clean_output=False,
        backup_directory=str(directory / "backups"),
        allowed_hosts=["127.0.0.1", "localhost", "testserver"],
        sqlite_timeout_seconds=0.05,
    )
    # 合成环境禁止用开发机凭据查询真实行情。
    data["research"]["data"]["sources"]["hithink"]["enabled"] = False
    data["security"]["api_token"] = ""
    data["logging"]["directory"] = str(directory / "logs")
    data["research"]["storage"]["workflow_dir"] = str(directory / "private/workflow")
    data.update(overrides)
    path = directory / "settings.toml"
    save_config(path, data)
    return path


def settings_for(directory: Path, **overrides: object) -> Settings:
    return load_settings(write_config(directory, **overrides))


def synthetic_row(model, **values):
    """将可读的合成时间样本转换为当前 ORM 类型，再通过统一工厂创建测试记录。"""
    from sqlalchemy import DateTime, inspect

    from app.clock import database_time

    columns = inspect(model).columns
    converted = {
        key: database_time(value)
        if key in columns and isinstance(columns[key].type, DateTime) and isinstance(value, str)
        else value
        for key, value in values.items()
    }
    return model.create(**converted)
