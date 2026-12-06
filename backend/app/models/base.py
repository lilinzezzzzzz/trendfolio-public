"""统一数据库模型基类；账本和研究记录保持追加语义。"""

from collections.abc import Iterable
from typing import Any

from app.utils.database import AuditActor, Base, ModelMixin
from app.utils.database.types import ColumnKey


class AppendOnlyModel(ModelMixin):
    __abstract__ = True

    @classmethod
    def has_deleted_at_column(cls) -> bool:
        return False

    @classmethod
    def prepare_update_values(
        cls,
        updates: Iterable[tuple[ColumnKey, Any]],
        *,
        audit_actor: AuditActor | None = None,
    ) -> dict[str, Any]:
        raise ValueError(f"{cls.__name__} is append-only and cannot be updated")


__all__ = ["Base", "ModelMixin", "AppendOnlyModel"]
