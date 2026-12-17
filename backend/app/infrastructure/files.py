"""原子 JSON 文件与跨进程锁；等待可取消，资源由上下文管理器释放。"""

import asyncio
import fcntl
import json
import os
import tempfile
from collections.abc import AsyncGenerator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.research_settings import StorageSettings


@asynccontextmanager
async def file_lock(
    path: Path, *, wait_settings: StorageSettings | None = None
) -> AsyncGenerator[None]:
    """默认只尝试一次，提供等待配置时按超时和轮询间隔重试。"""
    loop = asyncio.get_running_loop()
    started = loop.time()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if wait_settings is None:
                    raise
                if loop.time() - started >= wait_settings.lock_timeout_seconds:
                    raise TimeoutError("研究文件正由另一个任务使用，等待已超过配置时限") from None
                await asyncio.sleep(wait_settings.lock_poll_seconds)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


class FileStorage:
    def __init__(self, directory: Path, settings: StorageSettings) -> None:
        self.directory = directory
        self._settings = settings

    def lock(self, path: Path, *, wait: bool = True) -> AbstractAsyncContextManager[None]:
        return file_lock(path, wait_settings=self._settings if wait else None)

    def exists(self, path: Path) -> bool:
        return path.exists()

    def read_text(self, path: Path) -> str:
        return path.read_text(encoding="utf-8")

    def read_optional_text(self, path: Path) -> str:
        return self.read_text(path) if path.is_file() else ""

    def read_json(self, path: Path) -> dict[str, Any]:
        return json.loads(self.read_text(path))

    def read_optional_json(self, path: Path) -> dict[str, Any] | None:
        return self.read_json(path) if path.is_file() else None

    def write_text(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def write_json(self, path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", dir=path.parent, delete=False, encoding="utf-8"
            ) as handle:
                temporary = handle.name
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            if temporary and Path(temporary).exists():
                Path(temporary).unlink()
