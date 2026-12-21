"""研究文件的布局、内容寻址、原子写入与跨进程锁协议。"""

import json
import re
from contextlib import AbstractAsyncContextManager
from datetime import date
from pathlib import Path
from typing import Any

from app.errors import DomainError
from app.utils.hashing import json_sha256

from .files import FileStorage


class NoteExportConflict(DomainError):
    """已存在的本地导出与数据库笔记不一致。"""


class ResearchArchive:
    def __init__(self, storage: FileStorage) -> None:
        self._storage = storage

    @property
    def directory(self) -> Path:
        return self._storage.directory

    def context_lock(self, *, wait: bool = True) -> AbstractAsyncContextManager[None]:
        return self._storage.lock(self.directory / ".export.lock", wait=wait)

    def configuration_lock(self) -> AbstractAsyncContextManager[None]:
        return self._storage.lock(self.directory / ".strategy-configuration.lock")

    def _note_file(self, note_id: str) -> Path:
        return self.directory / "notes" / f"{note_id}.json"

    def note_export_matches(self, note: dict[str, Any]) -> bool:
        path = self._note_file(note["id"])
        if path.is_symlink() or path.parent.is_symlink():
            return False
        try:
            exported = self._storage.read_optional_json(path)
            # 比较 JSON 内容，保留布尔值与数字的类型差异。
            return json.dumps(exported, sort_keys=True) == json.dumps(note, sort_keys=True)
        except OSError, ValueError:
            return False

    def export_note(self, note: dict[str, Any], *, repair: bool = False) -> None:
        path = self._note_file(note["id"])
        if path.is_symlink() or path.parent.is_symlink():
            raise NoteExportConflict("笔记导出路径包含符号链接，请先核对本地目录和文件。")
        if self.note_export_matches(note):
            return
        if path.exists():
            if not path.is_file():
                raise NoteExportConflict("笔记导出位置被非普通文件占用，请先核对本地路径。")
            if not repair:
                raise NoteExportConflict("本地笔记文件与数据库记录不一致，请确认重新导出。")
        self._storage.write_json(path, note)

    def note_export_missing(self, note_id: str) -> bool:
        path = self._note_file(note_id)
        return not (path.exists() or path.is_symlink() or path.parent.is_symlink())

    def export_missing_note(self, note: dict[str, Any]) -> None:
        if self.note_export_missing(note["id"]):
            self._storage.write_json(self._note_file(note["id"]), note)

    def note_reference(self, note: dict[str, Any]) -> dict[str, Any]:
        """保留原始笔记，默认研究输入只附带索引，避免重带历史账户正文。"""
        keys = {
            "id",
            "created_at",
            "category",
            "author",
            "resolves_note_id",
            "based_on_report_id",
            "context_version",
        }
        return {
            **{key: value for key, value in note.items() if key in keys},
            "note_file": str(self._note_file(note["id"])),
        }

    @staticmethod
    def report_summary(report: dict[str, Any]) -> dict[str, Any]:
        keys = {
            "id",
            "created_at",
            "analysis_at",
            "slot",
            "status",
            "trends",
            "intraday",
            "quality_warnings",
            "collection",
            "context_version",
            "material_source_version",
            "market_evidence_file",
            "research_targets",
        }
        return {key: value for key, value in report.items() if key in keys}

    def context_payload(self, context: dict[str, Any], note_limit: int) -> dict[str, Any]:
        payload = dict(context)
        evidence = {
            "calendar": payload["calendar"],
            "daily_evidence": payload.pop("daily_evidence"),
        }
        fingerprint = json_sha256(evidence)
        evidence_path = self.directory / "evidence" / f"{fingerprint}.json"
        if self._storage.exists(evidence_path):
            if self._storage.read_json(evidence_path) != evidence:
                raise DomainError("历史行情证据文件被修改，已停止覆盖滚动上下文")
        else:
            self._storage.write_json(evidence_path, evidence)
        payload["market_evidence_file"] = str(evidence_path)
        payload["daily_evidence_summary"] = {
            symbol: {
                adjustment: {
                    "sessions_in_file": len(rows),
                    "first_date": rows[0]["trade_date"] if rows else None,
                    "last_date": rows[-1]["trade_date"] if rows else None,
                    "recent_five": rows[-5:],
                }
                for adjustment, rows in series.items()
            }
            for symbol, series in evidence["daily_evidence"].items()
        }
        # 历史报告只带行情摘要；完整正文仍可通过历史报告入口读取。
        payload["recent_reports"] = [
            self.report_summary(report) for report in payload["recent_reports"]
        ]
        if payload["last_ready_report"]:
            payload["last_ready_report"] = self.report_summary(payload["last_ready_report"])
        payload["recent_notes"] = payload["recent_notes"][:note_limit]
        return payload

    def check_bundle(self, payload: dict[str, Any]) -> dict[str, Any]:
        values = {k: v for k, v in payload.items() if k != "context_hash"}
        if payload.get("context_hash") != json_sha256(values):
            raise DomainError("上下文包被修改，请核对原始资料后重新准备")
        self.context_evidence(payload)
        return payload

    def context_evidence(self, payload: dict[str, Any]) -> dict[str, Any]:
        evidence_path = Path(payload["market_evidence_file"])
        expected = self.directory / "evidence" / evidence_path.name
        if evidence_path.resolve() != expected.resolve() or not re.fullmatch(
            r"[0-9a-f]{64}\.json", expected.name
        ):
            raise DomainError("无效的行情证据路径")
        evidence = self._storage.read_json(expected)
        if json_sha256(evidence) != expected.stem:
            raise DomainError("历史行情证据文件被修改，已停止复用上下文")
        return evidence

    def prepared_context(self, version: str | None = None) -> dict[str, Any] | None:
        if version is not None and not re.fullmatch(r"[0-9a-f]{64}", version):
            raise DomainError("无效的上下文版本")
        path = (
            self.directory / "contexts" / f"{version}.json"
            if version
            else self.directory / "current_context.json"
        )
        payload = self._storage.read_optional_json(path)
        if payload and payload.get("context_version"):
            return self.check_bundle(payload)
        return None

    def freeze_context(
        self,
        context: dict[str, Any],
        note_limit: int,
        *,
        publish: bool = True,
    ) -> dict[str, Any]:
        version = context["context_version"]
        existing = self.prepared_context(version)
        if existing is None:
            payload = self.context_payload(context, note_limit)
            # 个人账户不进入默认研究资料包，原数据仍保留。
            for key in (
                "account",
                "baseline",
                "initial_user_context_not_current_account",
                "recent_executed_records",
                "executed_records_truncated",
                "preferences",
            ):
                payload.pop(key, None)
            payload["context_hash"] = json_sha256(payload)
            self._storage.write_json(self.directory / "contexts" / f"{version}.json", payload)
        else:
            payload = existing
        if publish:
            current = self._storage.read_optional_json(self.directory / "current_context.json")
            if current and current.get("context_version") == version and current != payload:
                raise DomainError("当前上下文与已归档版本不一致，已停止复用")
            if not current or current.get("context_version") != version:
                self._storage.write_json(self.directory / "current_context.json", payload)
        return payload

    def material_cache(self, revision: str) -> dict[str, Any] | None:
        if not re.fullmatch(r"[0-9a-f]{64}", revision):
            raise DomainError("无效的资料修订标识")
        payload = self._storage.read_optional_json(
            self.directory / "materials" / f"{revision}.json"
        )
        if payload is None:
            return None
        values = {key: value for key, value in payload.items() if key != "cache_hash"}
        if payload.get("cache_hash") != json_sha256(values):
            raise DomainError("资料缓存被修改，已停止复用")
        return values

    def save_material_cache(self, payload: dict[str, Any]) -> None:
        self._storage.write_json(
            self.directory / "materials" / f"{payload['assessment_revision']}.json",
            {**payload, "cache_hash": json_sha256(payload)},
        )

    def data_lock(self, kind: str, symbol: str) -> AbstractAsyncContextManager[None]:
        if kind not in {"daily", "intraday", "hithink"} or not re.fullmatch(r"\d{6}", symbol):
            raise DomainError("无效的资料锁标识")
        return self._storage.lock(self.directory / "locks" / f"{kind}-{symbol}.lock")

    def _hithink_path(self, symbol: str, cutoff: date) -> Path:
        if not re.fullmatch(r"[15][0-9]{5}", symbol):
            raise DomainError("无效的场内基金代码")
        return self.directory / "hithink" / cutoff.isoformat() / f"{symbol}.json"

    def hithink_cache(self, symbol: str, cutoff: date) -> dict[str, Any] | None:
        item = self._storage.read_optional_json(self._hithink_path(symbol, cutoff))
        if item is None:
            return None
        if not isinstance(item, dict) or item.pop("cache_hash", None) != json_sha256(item):
            raise DomainError("同花顺缓存校验失败")
        return item

    def save_hithink_cache(self, symbol: str, cutoff: date, payload: dict[str, Any]) -> None:
        self._storage.write_json(
            self._hithink_path(symbol, cutoff),
            {**payload, "cache_hash": json_sha256(payload)},
        )

    def intraday_cache(self, symbol: str, day: str) -> dict[str, Any] | None:
        date.fromisoformat(day)
        if not re.fullmatch(r"\d{6}", symbol):
            raise DomainError("无效的证券代码")
        return self._storage.read_optional_json(
            self.directory / "intraday" / day / f"{symbol}.json"
        )

    def save_intraday_cache(self, symbol: str, day: str, payload: dict[str, Any]) -> None:
        date.fromisoformat(day)
        if not re.fullmatch(r"\d{6}", symbol):
            raise DomainError("无效的证券代码")
        self._storage.write_json(self.directory / "intraday" / day / f"{symbol}.json", payload)

    def save_report(self, record: dict[str, Any]) -> None:
        self._storage.write_json(self.directory / "reports" / f"{record['id']}.json", record)
