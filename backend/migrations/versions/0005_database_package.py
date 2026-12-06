"""采用 UUIDv7、UTC 审计和原生 JSON；账本序号独立于记录身份。"""

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid7

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def _schema() -> sa.MetaData:
    metadata = sa.MetaData()
    sa.Table(
        "baseline",
        metadata,
        sa.Column("key", sa.String(length=20), primary_key=False, nullable=False),
        sa.Column("payload", sa.JSON(), primary_key=False, nullable=False),
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("creator_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("creator_type", sa.String(length=32), primary_key=False, nullable=False),
        sa.Column("updater_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("updater_type", sa.String(length=32), primary_key=False, nullable=True),
        sa.Column("updated_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.Column("created_at", sa.DateTime(), primary_key=False, nullable=False),
        sa.Column("deleted_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.UniqueConstraint("key"),
    )
    sa.Table(
        "daily_bars",
        metadata,
        sa.Column("symbol", sa.String(length=6), primary_key=False, nullable=False),
        sa.Column("trade_date", sa.String(length=10), primary_key=False, nullable=False),
        sa.Column("adjustment", sa.String(length=8), primary_key=False, nullable=False),
        sa.Column("open", sa.String(length=40), primary_key=False, nullable=False),
        sa.Column("high", sa.String(length=40), primary_key=False, nullable=False),
        sa.Column("low", sa.String(length=40), primary_key=False, nullable=False),
        sa.Column("close", sa.String(length=40), primary_key=False, nullable=False),
        sa.Column("volume", sa.String(length=40), primary_key=False, nullable=False),
        sa.Column("source", sa.String(length=160), primary_key=False, nullable=False),
        sa.Column("fetched_at", sa.DateTime(), primary_key=False, nullable=False),
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("creator_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("creator_type", sa.String(length=32), primary_key=False, nullable=False),
        sa.Column("updater_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("updater_type", sa.String(length=32), primary_key=False, nullable=True),
        sa.Column("updated_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.Column("created_at", sa.DateTime(), primary_key=False, nullable=False),
        sa.Column("deleted_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.UniqueConstraint("symbol", "trade_date", "adjustment"),
    )
    sa.Table(
        "holdings_snapshots",
        metadata,
        sa.Column("request_id", sa.String(length=64), primary_key=False, nullable=False),
        sa.Column("payload", sa.JSON(), primary_key=False, nullable=False),
        sa.Column("covered_ledger_sequence", sa.Integer(), primary_key=False, nullable=False),
        sa.Column("confirmed_at", sa.DateTime(), primary_key=False, nullable=False),
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("creator_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("creator_type", sa.String(length=32), primary_key=False, nullable=False),
        sa.Column("updater_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("updater_type", sa.String(length=32), primary_key=False, nullable=True),
        sa.Column("updated_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.Column("created_at", sa.DateTime(), primary_key=False, nullable=False),
        sa.Column("deleted_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.UniqueConstraint("request_id"),
    )
    sa.Table(
        "ledger_entries",
        metadata,
        sa.Column("sequence", sa.Integer(), primary_key=False, nullable=False),
        sa.Column("request_id", sa.String(length=64), primary_key=False, nullable=False),
        sa.Column("occurred_at", sa.DateTime(), primary_key=False, nullable=False),
        sa.Column("kind", sa.String(length=20), primary_key=False, nullable=False),
        sa.Column("symbol", sa.String(length=6), primary_key=False, nullable=True),
        sa.Column("quantity", sa.Integer(), primary_key=False, nullable=False),
        sa.Column("unit_price", sa.String(length=40), primary_key=False, nullable=False),
        sa.Column("fees_fen", sa.Integer(), primary_key=False, nullable=False),
        sa.Column("amount_fen", sa.Integer(), primary_key=False, nullable=False),
        sa.Column("note", sa.String(length=500), primary_key=False, nullable=False),
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("creator_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("creator_type", sa.String(length=32), primary_key=False, nullable=False),
        sa.Column("updater_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("updater_type", sa.String(length=32), primary_key=False, nullable=True),
        sa.Column("updated_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.Column("created_at", sa.DateTime(), primary_key=False, nullable=False),
        sa.Column("deleted_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.CheckConstraint("sequence > 0", name="ck_ledger_sequence_positive"),
        sa.UniqueConstraint("request_id"),
        sa.UniqueConstraint("sequence"),
    )
    sa.Table(
        "market_versions",
        metadata,
        sa.Column("symbol", sa.String(length=6), primary_key=False, nullable=False),
        sa.Column("revision", sa.Integer(), primary_key=False, nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), primary_key=False, nullable=True),
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("creator_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("creator_type", sa.String(length=32), primary_key=False, nullable=False),
        sa.Column("updater_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("updater_type", sa.String(length=32), primary_key=False, nullable=True),
        sa.Column("updated_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.Column("created_at", sa.DateTime(), primary_key=False, nullable=False),
        sa.Column("deleted_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.UniqueConstraint("symbol"),
    )
    sa.Table(
        "preferences",
        metadata,
        sa.Column("key", sa.String(length=20), primary_key=False, nullable=False),
        sa.Column("payload", sa.JSON(), primary_key=False, nullable=False),
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("creator_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("creator_type", sa.String(length=32), primary_key=False, nullable=False),
        sa.Column("updater_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("updater_type", sa.String(length=32), primary_key=False, nullable=True),
        sa.Column("updated_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.Column("created_at", sa.DateTime(), primary_key=False, nullable=False),
        sa.Column("deleted_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.UniqueConstraint("key"),
    )
    sa.Table(
        "research_reports",
        metadata,
        sa.Column("payload", sa.JSON(), primary_key=False, nullable=False),
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("creator_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("creator_type", sa.String(length=32), primary_key=False, nullable=False),
        sa.Column("updater_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("updater_type", sa.String(length=32), primary_key=False, nullable=True),
        sa.Column("updated_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.Column("created_at", sa.DateTime(), primary_key=False, nullable=False),
        sa.Column("deleted_at", sa.DateTime(), primary_key=False, nullable=True),
    )
    sa.Table(
        "research_targets",
        metadata,
        sa.Column("symbol", sa.String(length=6), primary_key=False, nullable=False),
        sa.Column("name", sa.String(length=50), primary_key=False, nullable=False),
        sa.Column("revision", sa.Integer(), primary_key=False, nullable=False),
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("creator_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("creator_type", sa.String(length=32), primary_key=False, nullable=False),
        sa.Column("updater_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("updater_type", sa.String(length=32), primary_key=False, nullable=True),
        sa.Column("updated_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.Column("created_at", sa.DateTime(), primary_key=False, nullable=False),
        sa.Column("deleted_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.UniqueConstraint("symbol"),
    )
    sa.Table(
        "sync_runs",
        metadata,
        sa.Column("symbol", sa.String(length=6), primary_key=False, nullable=False),
        sa.Column("status", sa.String(length=20), primary_key=False, nullable=False),
        sa.Column("detail", sa.Text(), primary_key=False, nullable=False),
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("creator_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("creator_type", sa.String(length=32), primary_key=False, nullable=False),
        sa.Column("updater_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("updater_type", sa.String(length=32), primary_key=False, nullable=True),
        sa.Column("updated_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.Column("created_at", sa.DateTime(), primary_key=False, nullable=False),
        sa.Column("deleted_at", sa.DateTime(), primary_key=False, nullable=True),
    )
    sa.Table(
        "trading_calendar",
        metadata,
        sa.Column("key", sa.String(length=20), primary_key=False, nullable=False),
        sa.Column("payload", sa.JSON(), primary_key=False, nullable=False),
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("creator_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("creator_type", sa.String(length=32), primary_key=False, nullable=False),
        sa.Column("updater_id", sa.Uuid(), primary_key=False, nullable=True),
        sa.Column("updater_type", sa.String(length=32), primary_key=False, nullable=True),
        sa.Column("updated_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.Column("created_at", sa.DateTime(), primary_key=False, nullable=False),
        sa.Column("deleted_at", sa.DateTime(), primary_key=False, nullable=True),
        sa.UniqueConstraint("key"),
    )
    return metadata


INDEXES = {
    "baseline": [],
    "daily_bars": [
        ("ix_daily_bars_symbol", ["symbol"], False),
        ("ix_daily_bars_trade_date", ["trade_date"], False),
    ],
    "holdings_snapshots": [],
    "ledger_entries": [("ix_ledger_entries_occurred_at", ["occurred_at"], False)],
    "market_versions": [],
    "preferences": [],
    "research_reports": [],
    "research_targets": [],
    "sync_runs": [],
    "trading_calendar": [],
}


def _utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Migration requires timezone-qualified source timestamps")
    return parsed.astimezone(UTC).replace(tzinfo=None)


def _reference_table(key: str, parent: str) -> str | None:
    if key in {"resolves_note_id", "based_on_report_id", "previous_report_id"}:
        return "research_reports"
    if key == "id" and parent in {
        "recent_reports",
        "recent_notes",
        "pending_plans",
        "last_ready_report",
    }:
        return "research_reports"
    if key == "holdings_snapshot_id":
        return "holdings_snapshots"
    if key == "id" and parent == "ledger":
        return "ledger_entries"
    return None


def _references(value: Any, parent: str = "") -> Iterator[tuple[str, int]]:
    if isinstance(value, list):
        for item in value:
            if parent == "executed_ids" and type(item) is int:
                yield "ledger_entries", item
            else:
                yield from _references(item, parent)
    elif isinstance(value, dict):
        for key, item in value.items():
            table = _reference_table(key, parent)
            if table and type(item) is int:
                yield table, item
            else:
                yield from _references(item, key)


def _payload_references(
    value: Any, identities: dict[tuple[str, int], UUID], parent: str = ""
) -> Any:
    """一次性转换声明的逻辑引用；正文、证据和历史归档文件不改写。"""
    if isinstance(value, list):
        return [
            str(identities["ledger_entries", item])
            if parent == "executed_ids" and type(item) is int
            else _payload_references(item, identities, parent)
            for item in value
        ]
    if isinstance(value, dict):
        converted = {}
        for key, item in value.items():
            table = _reference_table(key, parent)
            converted[key] = (
                str(identities[table, item])
                if table and type(item) is int
                else _payload_references(item, identities, key)
            )
        return converted
    return value


def _identities(
    connection: sa.Connection, mapping: sa.Table, needed: set[tuple[str, int]]
) -> dict[tuple[str, int], UUID]:
    keys = sorted(needed)
    found = {}
    for start in range(0, len(keys), 500):
        for name, old_id, identity in connection.execute(
            sa.select(mapping.c.table_name, mapping.c.old_id, mapping.c.identity).where(
                sa.tuple_(mapping.c.table_name, mapping.c.old_id).in_(keys[start : start + 500])
            )
        ):
            found[name, old_id] = UUID(identity)
    if len(found) != len(needed):
        raise ValueError("Unresolved logical reference; migration rolled back")
    return found


def upgrade() -> None:
    connection = op.get_bind()
    metadata = _schema()
    legacy = sa.MetaData()
    mapping = sa.Table(
        "_uuid_id_map",
        sa.MetaData(),
        sa.Column("table_name", sa.String(40), primary_key=True),
        sa.Column("old_id", sa.Integer(), primary_key=True),
        sa.Column("identity", sa.String(36), nullable=False),
    )
    mapping.create(connection)
    # 先为全部记录分配身份，允许研究记录引用尚未复制的后续记录。
    for name in metadata.tables:
        source = sa.Table(name, legacy, autoload_with=connection)
        if "id" not in source.c:
            continue
        result = connection.execute(sa.select(source.c.id).order_by(source.c.id))
        try:
            while rows := result.fetchmany(500):
                connection.execute(
                    mapping.insert(),
                    [
                        {"table_name": name, "old_id": row.id, "identity": str(uuid7())}
                        for row in rows
                    ],
                )
        finally:
            result.close()
    for name, target in metadata.tables.items():
        staging = target.to_metadata(sa.MetaData(), name=f"_uuid_{name}")
        staging.create(connection)
        source = legacy.tables[name]
        result = connection.execute(
            sa.select(source).order_by(source.c.id if "id" in source.c else source.c.symbol)
        )
        try:
            while rows := result.mappings().fetchmany(500):
                sources = [dict(row) for row in rows]
                needed = {(name, row["id"]) for row in sources if "id" in row}
                for row in sources:
                    if "payload_json" in row:
                        row["payload"] = json.loads(row.pop("payload_json"))
                        if not isinstance(row["payload"], dict):
                            raise ValueError(f"Expected JSON object in {name}")
                        needed.update(_references(row["payload"]))
                identities = _identities(connection, mapping, needed)
                batch = []
                for source_row in sources:
                    values = dict(source_row)
                    source_id = values.pop("id", None)
                    created = next(
                        (
                            values[field]
                            for field in ("created_at", "confirmed_at", "fetched_at", "updated_at")
                            if values.get(field)
                        ),
                        None,
                    )
                    if created is None:
                        raise ValueError(f"Missing timestamp in {name}")
                    values["id"] = identities[name, source_id] if source_id is not None else uuid7()
                    values["created_at"] = _utc(created)
                    values["updated_at"] = _utc(source_row.get("updated_at") or created)
                    values.update(
                        creator_id=None,
                        creator_type="system",
                        updater_id=None,
                        updater_type=None,
                        deleted_at=None,
                    )
                    if "payload" in values:
                        values["payload"] = _payload_references(values["payload"], identities)
                    for field in ("occurred_at", "confirmed_at", "fetched_at"):
                        if field in values:
                            values[field] = _utc(values[field])
                    if name in {"baseline", "preferences", "trading_calendar"}:
                        values["key"] = "default"
                    if name == "ledger_entries":
                        values["sequence"] = source_id
                    if name == "holdings_snapshots":
                        values["covered_ledger_sequence"] = values.pop("covered_ledger_id")
                    if name == "research_targets":
                        active = values.pop("active")
                        values["deleted_at"] = None if active else values["updated_at"]
                    batch.append(values)
                connection.execute(staging.insert(), batch)
        finally:
            result.close()
        op.drop_table(name)
        op.rename_table(staging.name, name)
        for index_name, columns, unique in INDEXES[name]:
            op.create_index(index_name, name, columns, unique=unique)
    mapping.drop(connection)


def downgrade() -> None:
    raise RuntimeError(
        "UUID identity conversion is irreversible; restore a verified pre-upgrade backup"
    )
