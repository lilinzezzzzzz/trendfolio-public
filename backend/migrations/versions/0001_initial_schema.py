"""初始化数据库结构。

迁移版本：0001
前置版本：无
创建时间：2026-10-25 07:24:09.881478

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# Alembic 使用的迁移版本标识。
revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """升级数据库结构。"""
    # ### 以下命令由 Alembic 自动生成，请按实际需求核对。###
    op.create_table(
        "baseline",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "daily_bars",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(length=6), nullable=False),
        sa.Column("trade_date", sa.String(length=10), nullable=False),
        sa.Column("adjustment", sa.String(length=8), nullable=False),
        sa.Column("open", sa.String(length=40), nullable=False),
        sa.Column("high", sa.String(length=40), nullable=False),
        sa.Column("low", sa.String(length=40), nullable=False),
        sa.Column("close", sa.String(length=40), nullable=False),
        sa.Column("volume", sa.String(length=40), nullable=False),
        sa.Column("source", sa.String(length=160), nullable=False),
        sa.Column("fetched_at", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("symbol", "trade_date", "adjustment"),
    )
    with op.batch_alter_table("daily_bars", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_daily_bars_symbol"), ["symbol"], unique=False)
        batch_op.create_index(batch_op.f("ix_daily_bars_trade_date"), ["trade_date"], unique=False)

    op.create_table(
        "ledger_entries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("occurred_at", sa.String(length=40), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("symbol", sa.String(length=6), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.String(length=40), nullable=False),
        sa.Column("fees_fen", sa.Integer(), nullable=False),
        sa.Column("amount_fen", sa.Integer(), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("request_id"),
    )
    with op.batch_alter_table("ledger_entries", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_ledger_entries_occurred_at"), ["occurred_at"], unique=False
        )

    op.create_table(
        "preferences",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "research_reports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "sync_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(length=6), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "trading_calendar",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    # ### Alembic 自动生成命令结束。###


def downgrade() -> None:
    """回退数据库结构。"""
    # ### 以下命令由 Alembic 自动生成，请按实际需求核对。###
    op.drop_table("trading_calendar")
    op.drop_table("sync_runs")
    op.drop_table("research_reports")
    op.drop_table("preferences")
    with op.batch_alter_table("ledger_entries", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_ledger_entries_occurred_at"))

    op.drop_table("ledger_entries")
    with op.batch_alter_table("daily_bars", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_daily_bars_trade_date"))
        batch_op.drop_index(batch_op.f("ix_daily_bars_symbol"))

    op.drop_table("daily_bars")
    op.drop_table("baseline")
    # ### Alembic 自动生成命令结束。###
