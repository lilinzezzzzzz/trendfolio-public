"""建立独立研究列表，从已有持仓初始化，保留全部历史数据。"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "research_targets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(6), nullable=False),
        sa.Column("name", sa.String(50), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("symbol"),
    )
    # 仅在升级时建立初始观察列表，之后的持仓同步不覆盖用户维护的研究范围。
    op.execute(
        sa.text(
            """
            INSERT INTO research_targets
                (symbol, name, active, revision, created_at, updated_at)
            SELECT json_extract(p.value, '$.symbol'), json_extract(p.value, '$.name'),
                   1, 1,
                   strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'),
                   strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            FROM json_each(
                COALESCE(
                    (SELECT payload_json FROM holdings_snapshots ORDER BY id DESC LIMIT 1),
                    (SELECT payload_json FROM baseline WHERE id = 1)
                ), '$.positions'
            ) AS p
            WHERE CAST(json_extract(p.value, '$.quantity') AS INTEGER) > 0
            ORDER BY CAST(p.key AS INTEGER)
            """
        )
    )


def downgrade() -> None:
    op.drop_table("research_targets")
