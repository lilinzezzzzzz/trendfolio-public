"""Alembic 配置、期望版本与显式升级；不反向依赖运行时引擎。"""

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.config import BACKEND_ROOT, Settings
from app.utils.database_lock import operation_lock


def migration_config(settings: Settings, *, database_path: Path | None = None) -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    config.attributes["settings"] = settings
    config.attributes["database_path"] = (
        settings.database_path if database_path is None else database_path
    )
    return config


def migration_heads() -> set[str]:
    """只读取源码迁移历史，不加载配置或连接数据库。"""
    return set(ScriptDirectory(str(BACKEND_ROOT / "migrations")).get_heads())


def upgrade_database(settings: Settings) -> None:
    """显式维护入口持有互斥锁；引擎由 env.py 创建并关闭。"""
    with operation_lock(settings.database_path):
        command.upgrade(migration_config(settings), "head")
