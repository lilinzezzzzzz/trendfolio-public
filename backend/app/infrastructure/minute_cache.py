"""按通达信节点、证券、交易日和覆盖时间复用已核实的分钟资料。"""

import hashlib
import json
from pathlib import Path

from app.infrastructure.files import FileStorage


def content_hash(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


class MinuteCache:
    def __init__(self, storage: FileStorage, feed: str, symbol: str):
        self.storage = storage
        self.feed = feed
        self.symbol = symbol
        self.base = storage.directory / "volume-price-cache" / "tdx-min1-v1" / feed / symbol

    def day_directory(self, day: str) -> Path:
        path = self.base / day
        if not path.resolve().is_relative_to(self.storage.directory):
            raise ValueError("分钟缓存超出配置的研究目录")
        return path

    def load(self, day: str, times: list[str]) -> dict | None:
        for path in sorted(self.day_directory(day).glob("*.json")):
            if path.stem < times[-1].replace(":", ""):
                continue
            envelope = self.storage.read_json(path)
            record = envelope["record"]
            identity = (record["symbol"], record["day"], record["feed"])
            if (
                identity != (self.symbol, day, self.feed)
                or content_hash(record) != envelope["sha256"]
            ):
                raise ValueError("分钟缓存身份或校验值不符")
            if all(t in record["minutes"] for t in times):
                return record
        return None

    def save(
        self,
        day: str,
        through: str,
        minutes: dict,
        auction: dict,
        fetched: str,
        lunch_check: dict | None,
    ) -> None:
        record = {
            "symbol": self.symbol,
            "day": day,
            "feed": self.feed,
            "minutes": minutes,
            "auction": auction,
            "fetched_at": fetched,
            "lunch_check": lunch_check,
        }
        path = self.day_directory(day) / (through.replace(":", "") + ".json")
        self.storage.write_json(path, {"record": record, "sha256": content_hash(record)})
