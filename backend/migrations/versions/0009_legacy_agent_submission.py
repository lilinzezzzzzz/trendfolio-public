"""Persist the correlation ID for an in-flight compatible Agent send."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_execution_slots", sa.Column("legacy_submission_id", sa.Uuid()))


def downgrade() -> None:
    slots = sa.table("agent_execution_slots", sa.column("legacy_submission_id", sa.Uuid()))
    connection = op.get_bind()
    if connection.scalar(
        sa.select(sa.literal(1)).where(slots.c.legacy_submission_id.is_not(None)).limit(1)
    ):
        raise RuntimeError("A compatible Agent send still holds an execution slot.")
    op.drop_column("agent_execution_slots", "legacy_submission_id")
