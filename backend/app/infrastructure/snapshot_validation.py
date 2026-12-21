"""隔离保存每次验证的不可变样本和可重建报告。"""

import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.config import PROJECT_ROOT, SHANGHAI
from app.domain.snapshot_validation import STATIC, STEP, SYMBOLS, WINDOWS, Sample, slots
from app.infrastructure.files import FileStorage
from app.research_settings import StorageSettings
from app.utils.hashing import json_sha256

ROOT = PROJECT_ROOT / "private" / "hithink-validation"


def safe(path: Path) -> Path:
    if path.resolve() != path.absolute() or not path.is_relative_to(ROOT):
        raise ValueError("验证目录不能包含符号链接或越界路径")
    return path


class ValidationArchive:
    def __init__(self, path: Path, settings: StorageSettings) -> None:
        self.path = safe(path)
        self.storage = FileStorage(path, settings)

    @classmethod
    def create(
        cls,
        settings: StorageSettings,
        now: datetime,
        windows: list[str],
        calendar_source: str,
    ) -> ValidationArchive:
        run = now.strftime("%H%M%S") + "-" + uuid4().hex[:12]
        path = safe(ROOT / now.date().isoformat() / run)
        path.mkdir(parents=True, mode=0o700)
        archive = cls(path, settings)
        archive.storage.write_json(
            path / "manifest.json",
            {
                "schema": 1,
                "interval_seconds": STEP,
                "hithink_timestamp": "上游快照有效时间",
                "created_at": now.isoformat(),
                "timezone": "Asia/Shanghai",
                "calendar": calendar_source,
                "symbols": list(SYMBOLS),
                "windows": windows,
                "adjustment": "raw",
                "source_units": {"tencent": "手", "sina": "股", "hithink": "原值按份暂计，待核实"},
            },
        )
        (path / "samples.jsonl").touch(exist_ok=False)
        return archive

    @classmethod
    def open(cls, settings: StorageSettings, run: str | None) -> ValidationArchive:
        if not run:
            latest = max(
                safe(ROOT).glob("????-??-??/??????-????????????/manifest.json"), default=None
            )
            if latest is None:
                raise ValueError("尚无验证批次")
            run = str(latest.parent.relative_to(ROOT))
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}/[0-9]{6}-[a-f0-9]{12}", run):
            raise ValueError("RUN 应为 日期/批次号")
        return cls(ROOT / run, settings)

    def _raw_path(self, sample: Sample, source: str, retry: bool) -> Path:
        clock = sample.planned.astimezone(SHANGHAI).strftime("%H%M%S")
        name = f"{sample.symbol}-{clock}-{int(retry)}.json"
        return safe(self.path / "raw" / source / name)

    def append(self, sample: Sample, bodies: dict[tuple[str, bool], dict[str, Any]]) -> None:
        for attempt in sample.attempts:
            raw = bodies.get((attempt.source, attempt.retry))
            if raw is not None:
                path = self._raw_path(sample, attempt.source, attempt.retry)
                self.storage.write_json(path, raw)
                attempt.raw_hash = json_sha256(raw)
        payload = sample.model_dump(mode="json")
        record = {"sample": payload, "sha256": json_sha256(payload)}
        with safe(self.path / "samples.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, allow_nan=False) + "\n")

    def save_minutes(self, window: str, values: dict[str, Any]) -> None:
        self.storage.write_json(
            safe(self.path / "minute-bars" / (window.replace(":", "") + ".json")),
            {"values": values, "sha256": json_sha256(values)},
        )

    def load(self) -> tuple[list[str], list[Sample], dict[str, Any]]:
        day = date.fromisoformat(self.path.parent.name)
        manifest = self.storage.read_json(safe(self.path / "manifest.json"))
        windows = manifest["windows"]
        if (
            manifest["schema"] != 1
            or manifest["symbols"] != list(SYMBOLS)
            or not windows
            or not set(windows) <= set(WINDOWS + STATIC)
            or len(windows) != len(set(windows))
        ):
            raise ValueError("批次清单无效")
        valid = {w: set(slots(day, w)) for w in windows}
        samples = []
        seen = set()
        with safe(self.path / "samples.jsonl").open(encoding="utf-8") as stream:
            for line in stream:
                record = json.loads(line)
                if json_sha256(record["sample"]) != record["sha256"]:
                    raise ValueError("样本校验失败")
                sample = Sample.model_validate(record["sample"])
                key = sample.symbol, sample.planned
                if sample.planned not in valid.get(sample.window, set()) or key in seen:
                    raise ValueError("样本时间越界或重复")
                seen.add(key)
                attempts = set()
                for attempt in sample.attempts:
                    identity = attempt.source, attempt.retry
                    if identity in attempts:
                        raise ValueError("重复采样请求")
                    attempts.add(identity)
                    if attempt.raw_hash:
                        path = self._raw_path(sample, *identity)
                        if json_sha256(self.storage.read_json(path)) != attempt.raw_hash:
                            raise ValueError("原始报价校验失败")
                samples.append(sample)
        minutes = {}
        for w in windows:
            path = safe(self.path / "minute-bars" / (w.replace(":", "") + ".json"))
            payload = self.storage.read_optional_json(path)
            if payload is not None:
                if json_sha256(payload["values"]) != payload["sha256"]:
                    raise ValueError("分钟线校验失败")
                minutes[w] = payload["values"]
        return windows, sorted(samples, key=lambda sample: sample.planned), minutes

    def publish(self, summary: dict[str, Any], markdown: str) -> None:
        self.storage.write_json(safe(self.path / "summary.json"), summary)
        self.storage.write_text(safe(self.path / "report.md"), markdown)
