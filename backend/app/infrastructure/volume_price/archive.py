"""主量价证据和按绑定指纹复用的索引。调用方在同一把锁内完成查询、采集和保存。"""

import hashlib
import json
from collections.abc import Iterator
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from app.infrastructure.files import FileStorage
from app.utils.hashing import file_sha256, json_sha256

if TYPE_CHECKING:
    from app.infrastructure.volume_price.rules import CollectionRules

ARCHIVE_LOCK_NAME = ".archive.lock"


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
        self.index_path = cache / f"{json_sha256(binding)}.json"
        self.daily = binding["slot"] == "close" and binding.get("archive") != "by_request"

    def lock(self) -> AbstractAsyncContextManager[None]:
        # 常规日终与补充附件、报告发布共用目录锁，不按版本拆锁。
        if self.daily:
            return self.storage.lock(self.records / "close" / ARCHIVE_LOCK_NAME)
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
        # 只有普通日终共用同一天的文件，其他请求更新后原索引自然失效。
        if not matches and self.daily:
            return None
        if not matches or json_sha256(evidence) != pointer.get("sha256"):
            raise ValueError("量价冻结文件校验失败")
        return evidence, path

    def save(self, evidence: dict) -> Path:
        identifier = evidence["request_id"]
        path = self._path(identifier)
        path.parent.mkdir(parents=True, exist_ok=self.daily)
        self.storage.write_json(path, evidence)
        if evidence["data_gate"]["status"] == "ready":
            self.storage.write_json(
                self.index_path, {"request_id": identifier, "sha256": json_sha256(evidence)}
            )
        return path

    def freeze_rules(self, rules: CollectionRules, request_id: str, evidence_sha256: str) -> dict:
        """缓存命中时也绑定本次规则。历史快照按内容寻址，不随主证据更新。"""
        snapshot = {
            "request_id": request_id,
            "evidence_sha256": evidence_sha256,
            "collection_version": self.binding["collection_version"],
            **rules.snapshot(),
        }
        digest = json_sha256(snapshot)
        directory = self._path(request_id).parent
        path = directory / "rules" / f"{digest}.json"
        if not path.resolve().is_relative_to(directory.resolve()):
            raise ValueError("量价规则快照路径无效")
        if path.exists():
            if json_sha256(self.storage.read_json(path)) != digest:
                raise ValueError("量价规则快照校验失败")
        else:
            self.storage.write_json(path, snapshot)
        return {
            "file": str(path),
            "sha256": file_sha256(path),
            "collection_version": snapshot["collection_version"],
            "strategy_version": snapshot["strategy_version"],
            "template_version": snapshot["template_version"],
        }


def frozen_contexts(directory: Path) -> Iterator[tuple[str, dict]]:
    for path in (directory / "contexts").glob("*.json"):
        yield path.stem, json.loads(path.read_bytes())


def daily_evidence(context: dict, storage_root: Path) -> dict | None:
    evidence_path = context.get("market_evidence_file")
    if not isinstance(evidence_path, str) or not evidence_path:
        return None
    try:
        resolved_root = storage_root.resolve()
        path = Path(evidence_path).resolve()
    except OSError:
        return None
    if not path.is_relative_to(resolved_root) or not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text())
    except OSError, ValueError:
        return None
    return payload


class SupplementalArchive:
    """仅复用与当前主证据请求一致的补充文件。"""

    def __init__(self, storage: FileStorage, evidence_path: Path) -> None:
        self.storage = storage
        self.evidence_path = evidence_path
        self.path = evidence_path.parent / "supplemental-evidence.json"

    def lock(self) -> AbstractAsyncContextManager[None]:
        return self.storage.lock(self.path.parent / ARCHIVE_LOCK_NAME)

    def verify_main(self, request_id: str, expected_sha256: str) -> None:
        try:
            raw = self.evidence_path.read_bytes()
        except FileNotFoundError as exc:
            raise ValueError("主证据已不存在，请重新采集") from exc
        if (
            hashlib.sha256(raw).hexdigest() != expected_sha256
            or json.loads(raw)["request_id"] != request_id
        ):
            raise ValueError("主证据已变化，不能复用或写入本次补充附件")

    def lookup(self, request_id: str) -> dict | None:
        if not self.path.is_file():
            return None
        payload = self.storage.read_json(self.path)
        return payload if payload.get("evidence_request_id") == request_id else None

    def save(self, payload: dict) -> None:
        self.storage.write_json(self.path, payload)


def frozen_daily_bars(storage: FileStorage, evidence: dict) -> dict | None:
    path = Path(evidence["market_evidence_file"]).resolve()
    if not path.is_relative_to(storage.directory) or not path.is_file():
        return None
    symbol = evidence["binding"]["symbol"]
    return storage.read_json(path)["daily_evidence"][symbol]
