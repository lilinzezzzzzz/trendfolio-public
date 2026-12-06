"""记录行情批次修订，保留已有行情与研究数据。"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_versions",
        sa.Column("symbol", sa.String(6), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.Column("request_fingerprint", sa.String(64), nullable=True),
        sa.PrimaryKeyConstraint("symbol"),
    )
    op.execute(
        "INSERT INTO market_versions (symbol, revision, updated_at, request_fingerprint) "
        "SELECT symbol, 1, MAX(fetched_at), NULL FROM daily_bars GROUP BY symbol"
    )


def downgrade() -> None:
    op.drop_table("market_versions")
