"""Add project Agent task metadata, events, bindings and execution slots."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_tasks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("project", sa.String(), nullable=False),
        sa.Column("harness", sa.String(16), nullable=False),
        sa.Column("scope_id", sa.String(64), nullable=False),
        sa.Column("client_request_id", sa.Uuid(), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("conversation_id", sa.Uuid()),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("error_code", sa.String(64)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("last_seq", sa.Integer(), nullable=False),
        sa.UniqueConstraint("scope_id", "client_request_id"),
    )
    op.create_index("ix_agent_tasks_scope_created", "agent_tasks", ["scope_id", "created_at", "id"])
    op.create_index("ix_agent_tasks_retention", "agent_tasks", ["updated_at"])
    op.create_table(
        "agent_task_events",
        sa.Column("task_id", sa.Uuid(), primary_key=True),
        sa.Column("seq", sa.Integer(), primary_key=True),
        sa.Column("conversation_id", sa.Uuid()),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("error_code", sa.String(64)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "agent_session_bindings",
        sa.Column("project", sa.String(), primary_key=True),
        sa.Column("harness", sa.String(16), primary_key=True),
        sa.Column("conversation_id", sa.Uuid(), primary_key=True),
        sa.Column("scope_id", sa.String(64), nullable=False),
    )
    op.create_table(
        "agent_execution_slots",
        sa.Column("project", sa.String(), primary_key=True),
        sa.Column("harness", sa.String(16), nullable=False),
        sa.Column("scope_id", sa.String(64)),
        sa.Column("task_id", sa.Uuid()),
        sa.Column("conversation_id", sa.Uuid()),
        sa.Column("turn_id", sa.String()),
        sa.Column("may_have_sent", sa.Boolean(), nullable=False),
    )


def downgrade() -> None:
    connection = op.get_bind()
    for name in (
        "agent_execution_slots",
        "agent_tasks",
        "agent_session_bindings",
        "agent_task_events",
    ):
        table = sa.table(name)
        if connection.scalar(sa.select(sa.literal(1)).select_from(table).limit(1)):
            raise RuntimeError("Agent task metadata exists. Use the verified pre-upgrade backup.")
    op.drop_table("agent_execution_slots")
    op.drop_table("agent_session_bindings")
    op.drop_table("agent_task_events")
    op.drop_index("ix_agent_tasks_retention", table_name="agent_tasks")
    op.drop_index("ix_agent_tasks_scope_created", table_name="agent_tasks")
    op.drop_table("agent_tasks")
