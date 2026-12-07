"""Keep validated target-research output with its originating task."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_tasks", sa.Column("research_result", sa.JSON(none_as_null=True)))


def downgrade() -> None:
    tasks = sa.table("agent_tasks", sa.column("research_result", sa.JSON()))
    connection = op.get_bind()
    if connection.scalar(
        sa.select(sa.literal(1)).where(tasks.c.research_result.is_not(None)).limit(1)
    ):
        raise RuntimeError("Validated target research exists. Use the verified pre-upgrade backup.")
    op.drop_column("agent_tasks", "research_result")
