"""基于当前配置生成被 Git 忽略的本地 Vite 联调配置。"""

import re
import tomllib
from pathlib import Path

from app import config as app_config
from app.config import Settings, resolve_project_path, settings
from app.utils.path_safety import path_is_relative_to, paths_equal

DEFAULT_DEV_CONFIG_PATH = Path("configs/app.dev.local.toml")
_SECTION_HEADER = re.compile(r"^\s*\[[\w.-]+\]\s*(?:#.*)?$")
_SERVE_FRONTEND_LINE = re.compile(r"^(\s*serve_frontend\s*=\s*)(?:true|false)(\s*(?:#.*)?)$")


def prepare_dev_config(output_path: Path | None = None) -> Path:
    """从当前配置复制并关闭 serve_frontend，写入 *.local.toml，避免改动跟踪配置。"""
    source_path = settings.source_file
    project_root = app_config.PROJECT_ROOT
    target = resolve_project_path(DEFAULT_DEV_CONFIG_PATH if output_path is None else output_path)
    if not (target.name.endswith(".local.toml") and len(target.name) > len(".local.toml")):
        raise ValueError("Development configuration must use a *.local.toml filename")
    if path_is_relative_to(target, project_root) and not paths_equal(
        target.parent, project_root / "configs"
    ):
        raise ValueError("In-project development configuration must be inside configs/")
    if paths_equal(target, source_path):
        raise ValueError("Development configuration output must differ from source file")
    if path_is_relative_to(target, settings.frontend_dir):
        raise ValueError(
            "Development configuration must not be inside the public frontend directory"
        )
    if path_is_relative_to(target, project_root / ".run"):
        raise ValueError(
            "Development configuration must not use the service runtime directory .run"
        )

    raw_text = source_path.read_text(encoding="utf-8")
    lines = raw_text.splitlines(keepends=True)
    updated_lines: list[str] = []
    in_root = True
    replaced = 0
    for line in lines:
        line_ending = "\n" if line.endswith("\n") else ""
        body = line[:-1] if line_ending else line
        if in_root and _SECTION_HEADER.match(body):
            in_root = False
        if in_root:
            match = _SERVE_FRONTEND_LINE.match(body)
            if match:
                replaced += 1
                updated_lines.append(f"{match[1]}false{match[2]}{line_ending}")
                continue
        updated_lines.append(line)
    if replaced != 1:
        raise ValueError("Could not locate top-level serve_frontend in source configuration")

    updated_text = "".join(updated_lines)
    original_data = tomllib.loads(raw_text)
    updated_data = tomllib.loads(updated_text)
    if updated_data != {**original_data, "serve_frontend": False}:
        raise ValueError("Unexpected configuration diff while preparing development config")
    Settings.model_validate(updated_data)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(updated_text, encoding="utf-8")
    return target
