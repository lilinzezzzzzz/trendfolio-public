"""日内窗口分笔与历史分价缓存各自校验节点、时段和内容。"""

from contextlib import AbstractAsyncContextManager

from app.infrastructure.files import FileStorage
from app.utils.hashing import json_sha256


class WindowTickCache:
    def __init__(self, storage: FileStorage, identity: dict) -> None:
        self.storage = storage
        self.identity = identity
        directory = storage.directory / "volume-price-cache" / identity["format"]
        self.path = directory / f"{json_sha256(identity)}.json"
        if not self.path.resolve().is_relative_to(storage.directory):
            raise ValueError("窗口分笔缓存路径无效")

    def lock(self) -> AbstractAsyncContextManager[None]:
        return self.storage.lock(self.path.with_suffix(".lock"))

    def load(self) -> dict | None:
        if not self.path.is_file():
            return None
        envelope = self.storage.read_json(self.path)
        record = envelope["record"]
        if record["identity"] != self.identity or json_sha256(record) != envelope["sha256"]:
            raise ValueError("窗口分笔缓存校验失败")
        return record["ticks"]

    def save(self, ticks: dict) -> None:
        record = {"identity": self.identity, "ticks": ticks}
        self.storage.write_json(self.path, {"record": record, "sha256": json_sha256(record)})


class DistributionCache:
    def __init__(self, storage: FileStorage, symbol: str, feed: str) -> None:
        self.storage = storage
        self.symbol = symbol
        self.feed = feed
        self.base = storage.directory / "volume-price-cache" / "distribution-v1" / feed / symbol
        if not self.base.resolve().is_relative_to(storage.directory):
            raise ValueError("分笔缓存路径无效")

    def load(self, day: str) -> dict | None:
        path = self.base / f"{day}.json"
        if not path.is_file():
            return None
        envelope = self.storage.read_json(path)
        record = envelope["record"]
        identity = (record["symbol"], record["date"], record["feed"])
        if json_sha256(record) != envelope["sha256"] or identity != (self.symbol, day, self.feed):
            raise ValueError("分笔缓存校验失败")
        return record

    def save(self, day: str, record: dict, *, refresh: bool) -> None:
        path = self.base / f"{day}.json"
        if refresh or not path.is_file():
            self.storage.write_json(path, {"record": record, "sha256": json_sha256(record)})
