"""按标的和统计日保存交易所份额历史，读取时校验版本与时间。"""

from contextlib import AbstractAsyncContextManager
from datetime import datetime

from app.config import SHANGHAI
from app.infrastructure.files import FileStorage
from app.schemas.turnover import ShareObservation
from app.utils.hashing import json_sha256


class ShareCache:
    def __init__(self, storage: FileStorage, symbol: str) -> None:
        self.storage = storage
        self.symbol = symbol
        self.root = storage.directory / "volume-price-cache" / "fund-shares-v1" / symbol
        if not self.root.resolve().is_relative_to(storage.directory):
            raise ValueError("份额路径无效")

    def lock(self) -> AbstractAsyncContextManager[None]:
        return self.storage.lock(self.root / "history.lock")

    def load(self, day: str) -> list[ShareObservation] | None:
        path = self.root / f"{day}.json"
        if not path.is_file():
            return None
        envelope = self.storage.read_json(path)
        rows = envelope["versions"]
        if not rows or json_sha256({"versions": rows}) != envelope["sha256"]:
            raise ValueError("份额缓存内容不符")
        versions = [ShareObservation.model_validate(row) for row in rows]
        now = datetime.now(SHANGHAI)
        for item in versions:
            if item.symbol != self.symbol or item.stat_date != day or item.fetched_at > now:
                raise ValueError("份额缓存身份或取得时间不符")
        return versions

    def save(self, day: str, versions: list[ShareObservation]) -> None:
        rows = [v.model_dump(mode="json") for v in versions]
        envelope = {"versions": rows, "sha256": json_sha256({"versions": rows})}
        self.storage.write_json(self.root / f"{day}.json", envelope)
