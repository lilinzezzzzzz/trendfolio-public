"""主量价证据和按绑定指纹复用的索引。调用方在同一把锁内完成查询、采集和保存。"""

from contextlib import AbstractAsyncContextManager
from pathlib import Path
from uuid import UUID

from app.infrastructure.files import FileStorage
from app.infrastructure.minute_cache import content_hash


class WindowArchive:
    """普通日终按日更新，其余请求各自冻结；只有完整证据进入缓存。"""

    def __init__(self, storage: FileStorage, binding: dict) -> None:
        self.storage = storage
        self.binding = binding
        directory = storage.directory
        cache = directory / "volume-price-cache"
        self.records = directory.parent / "volume-price" / binding["symbol"] / binding["trade_date"]
        cache_safe = cache.resolve().is_relative_to(directory)
        records_safe = self.records.resolve().is_relative_to(directory.parent)
        if not cache_safe or not records_safe:
            raise ValueError("量价证据或缓存路径超出配置的研究目录")
        self.index_path = cache / f"{content_hash(binding)}.json"
        self.daily = binding["slot"] == "close" and binding.get("archive") != "by_request"

    def lock(self) -> AbstractAsyncContextManager[None]:
        return self.storage.lock(self.index_path.with_suffix(".lock"))

    def _path(self, identifier: str) -> Path:
        folder = "close" if self.daily else identifier
        return self.records / folder / "evidence.json"

    def lookup(self) -> tuple[dict, Path] | None:
        if not self.index_path.is_file():
            return None
        pointer = self.storage.read_json(self.index_path)
        if not isinstance(pointer, dict) or not isinstance(pointer.get("request_id"), str):
            raise ValueError("量价缓存索引无效")
        identifier = str(UUID(pointer["request_id"]))
        path = self._path(identifier)
        if not path.is_file():
            return None
        evidence = self.storage.read_json(path)
        if not isinstance(evidence, dict):
            raise ValueError("量价冻结文件校验失败")
        matches = (
            evidence.get("binding") == self.binding and evidence.get("request_id") == identifier
        )
        # 日终沿用旧版索引失效规则，兼容按日期原地更新的文件。
        if not matches and self.binding["slot"] == "close":
            return None
        if not matches or content_hash(evidence) != pointer.get("sha256"):
            raise ValueError("量价冻结文件校验失败")
        return evidence, path

    def save(self, evidence: dict) -> Path:
        identifier = evidence["request_id"]
        path = self._path(identifier)
        path.parent.mkdir(parents=True, exist_ok=self.daily)
        self.storage.write_json(path, evidence)
        if evidence["data_gate"]["status"] == "ready":
            self.storage.write_json(
                self.index_path, {"request_id": identifier, "sha256": content_hash(evidence)}
            )
        return path
