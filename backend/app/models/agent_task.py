"""Durable metadata for project Agent sends. Logical references have no SQL cascade."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class AgentTaskRecord(Base):
    __tablename__ = "agent_tasks"
    __table_args__ = (
        UniqueConstraint("scope_id", "client_request_id"),
        Index("ix_agent_tasks_scope_created", "scope_id", "created_at", "id"),
        Index("ix_agent_tasks_retention", "updated_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    project: Mapped[str]
    harness: Mapped[str] = mapped_column(String(16))
    scope_id: Mapped[str] = mapped_column(String(64))
    client_request_id: Mapped[UUID]
    request_digest: Mapped[str] = mapped_column(String(64))
    conversation_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(String(16))
    cancel_requested: Mapped[bool]
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    last_seq: Mapped[int]
    research_result: Mapped[dict | None] = mapped_column(
        JSON(none_as_null=True), deferred=True, deferred_raiseload=True
    )


class AgentTaskEventRecord(Base):
    __tablename__ = "agent_task_events"

    task_id: Mapped[UUID] = mapped_column(primary_key=True)
    seq: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(String(16))
    cancel_requested: Mapped[bool]
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime]


class AgentSessionBinding(Base):
    __tablename__ = "agent_session_bindings"

    project: Mapped[str] = mapped_column(primary_key=True)
    harness: Mapped[str] = mapped_column(String(16), primary_key=True)
    conversation_id: Mapped[UUID] = mapped_column(primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(64))


class AgentExecutionSlot(Base):
    __tablename__ = "agent_execution_slots"

    project: Mapped[str] = mapped_column(primary_key=True)
    harness: Mapped[str] = mapped_column(String(16))
    scope_id: Mapped[str | None] = mapped_column(String(64))
    task_id: Mapped[UUID | None]
    legacy_submission_id: Mapped[UUID | None]
    conversation_id: Mapped[UUID | None]
    turn_id: Mapped[str | None]
    may_have_sent: Mapped[bool]
