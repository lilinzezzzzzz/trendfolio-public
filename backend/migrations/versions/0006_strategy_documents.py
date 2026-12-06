"""Store research strategies and immutable Markdown revisions."""

from datetime import UTC, datetime
from uuid import uuid7

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def audit_columns():
    return [
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("creator_id", sa.Uuid()),
        sa.Column("creator_type", sa.String(32), nullable=False),
        sa.Column("updater_id", sa.Uuid()),
        sa.Column("updater_type", sa.String(32)),
        sa.Column("updated_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("deleted_at", sa.DateTime()),
    ]


def upgrade():
    strategies = op.create_table(
        "research_strategies",
        *audit_columns(),
        sa.Column("key", sa.String(), nullable=False, unique=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False),
    )
    revisions = op.create_table(
        "strategy_revisions",
        *audit_columns(),
        sa.Column("strategy_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.String(), nullable=False),
        sa.Column("symbols", sa.JSON(), nullable=False),
        sa.Column("markdown", sa.String(), nullable=False),
        sa.UniqueConstraint("strategy_id", "revision"),
    )
    identity = uuid7()
    audit = {"creator_type": "system", "created_at": datetime.now(UTC).replace(tzinfo=None)}
    op.bulk_insert(
        strategies,
        [dict(id=identity, key="default", revision=1, generation=1, archived=False, **audit)],
    )
    op.bulk_insert(
        revisions,
        [
            dict(
                id=uuid7(),
                strategy_id=identity,
                revision=1,
                name="日线趋势分类",
                description="结合均线方向、高低点结构与连续收盘确认判断 ETF 趋势阶段。",
                symbols=[],
                markdown=(
                    "# 日线趋势分类\n\n"
                    "先核对交易日历、来源、复权和已收盘日线。资料不足时将结论标为待核实。\n\n"
                    "结合收盘价与短中期均线的方向、相邻窗口的高低点结构判断趋势阶段，"
                    "按连续收盘日核对确认条件。计算窗口、阈值和逐项分类条件以本次日线计算说明为准。\n\n"
                    "按顺序匹配，首个成立的条件确定分类。\n\n"
                    "1. 下降趋势：短中期均向下、短均线在中均线下方，高低点均降低。\n"
                    "2. 下降中的反弹：中期向下、短期向上。\n"
                    "3. 上升趋势：短中期均向上、短均线在中均线上方，高低点均抬高。\n"
                    "4. 上升中的回调：中期向上、收盘低于短均线，高低点没有同时降低。\n"
                    "5. 趋势转弱：短期向下，且高低点均降低或收盘跌破前一窗口低点。\n"
                    "6. 震荡或企稳待确认：前述条件均未命中。\n\n"
                    "区分程序分类、支持与反向证据、失效条件和人工判断。\n"
                ),
                **audit,
            )
        ],
    )


def downgrade():
    raise RuntimeError("irreversible: preserve strategy documents and revisions")
