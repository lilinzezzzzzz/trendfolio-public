"""复用数据库包的模型、审计、软删除、JSON 和事务边界；只使用合成临时库。"""

from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

import pytest
from sqlalchemy import MetaData, String, select
from sqlalchemy.orm import Mapped, mapped_column

from app.utils.database import (
    AuditActor,
    BaseDao,
    JSONType,
    ModelMixin,
    new_async_engine,
    new_async_session_maker,
)

synthetic_metadata = MetaData()


class SyntheticRow(ModelMixin):
    __tablename__ = "synthetic_package_rows"
    metadata = synthetic_metadata
    label: Mapped[str] = mapped_column(String(40), unique=True)
    payload: Mapped[dict] = mapped_column(JSONType())


class SyntheticDao(BaseDao[SyntheticRow]):
    _model_cls = SyntheticRow


@pytest.fixture
async def package_store(tmp_path):
    engine = new_async_engine(
        database_uri=f"sqlite+aiosqlite:///{tmp_path / 'synthetic.sqlite3'}",
        echo=False,
        sqlite_explicit_transactions=True,
    )
    try:
        async with engine.begin() as connection:
            await connection.run_sync(synthetic_metadata.create_all)
        factory = new_async_session_maker(engine)
        yield engine, factory, SyntheticDao(session_provider=factory)
    finally:
        await engine.dispose()


async def test_model_create_populates_uuid_and_utc_audit(package_store):
    _engine, _factory, dao = package_store
    actor = AuditActor.task(UUID("00000000-0000-7000-8000-000000000001"))
    row = dao.create(
        audit_actor=actor,
        label="synthetic-audit",
        payload={"amount_fen": 10001},
        created_at=datetime(2026, 11, 17, 10, tzinfo=timezone(timedelta(hours=8))),
    )
    assert row.id.version == 7
    assert row.creator_type == "task" and row.creator_id == actor.actor_id
    assert row.created_at == datetime(2026, 11, 17, 2)
    assert row.updater_id is None and row.updater_type is None
    await dao.insert(row)
    saved = await dao.query_by_primary_id(row.id)
    assert saved is not None and saved.payload == {"amount_fen": 10001}
    assert saved.created_at.replace(tzinfo=UTC).hour == 2


async def test_json_mutation_and_soft_delete_policy(package_store):
    _engine, factory, dao = package_store
    row = dao.create(label="synthetic-json", payload={"amount_fen": 10001})
    await dao.insert(row)
    async with factory() as session, session.begin():
        persisted = await session.get(SyntheticRow, row.id)
        assert persisted is not None
        persisted.payload["amount_fen"] = 20002
    saved = await dao.query_by_primary_id(row.id)
    assert saved is not None and saved.payload["amount_fen"] == 20002
    await dao.soft_delete(saved)
    assert await dao.query_by_primary_id(row.id) is None
    deleted = await dao.query_by_primary_id(row.id, include_deleted=True)
    assert deleted is not None and deleted.deleted_at is not None
    await dao.restore(deleted)
    assert await dao.query_by_primary_id(row.id) is not None


async def test_caller_owned_update_rolls_back_as_one_transaction(package_store):
    _engine, factory, dao = package_store
    row = dao.create(label="synthetic-owner", payload={"amount_fen": 10001})
    await dao.insert(row)
    async with factory() as session:
        async with session.begin():
            statement = dao.update_stmt(
                SyntheticRow.id == row.id,
                values={"label": "must-roll-back"},
                audit_actor=AuditActor.system(),
            )
            assert await dao.execute_update(statement, session=session) == 1
            assert session.in_transaction()
            await session.rollback()
    saved = await dao.query_by_primary_id(row.id)
    assert saved is not None and saved.label == "synthetic-owner"
    assert saved.updater_type is None


async def test_statement_factories_reject_unscoped_or_managed_updates(package_store):
    _engine, _factory, dao = package_store
    with pytest.raises(ValueError, match="explicit conditions"):
        dao.update_stmt(values={"label": "unscoped"})
    for field in ["id", "creator_type", "created_at", "updated_at", "unknown"]:
        with pytest.raises(ValueError, match="Unknown or managed"):
            dao.update_stmt(SyntheticRow.label == "synthetic", values={field: None})


async def test_pagination_uses_explicit_order_and_caller_session(package_store):
    _engine, factory, dao = package_store
    await dao.insert_rows(
        rows=[{"label": f"synthetic-{index}", "payload": {}} for index in range(5)]
    )
    async with factory() as session:
        page = await dao.fetch_page(
            dao.select_stmt().order_by(SyntheticRow.label, SyntheticRow.id),
            page=2,
            limit=2,
            session=session,
        )
        assert page.total == 5
        assert [row.label for row in page.items] == ["synthetic-2", "synthetic-3"]
        assert await session.scalar(select(SyntheticRow.label).limit(1)) is not None


async def test_direct_model_binding_uses_only_caller_session_and_rolls_back(package_store):
    _engine, factory, _provided_dao = package_store
    dao = BaseDao(model_cls=SyntheticRow)
    row = dao.create(label="synthetic-direct-binding", payload={"amount_fen": 12345})
    async with factory() as session:
        with pytest.raises(RuntimeError, match="synthetic rollback"):
            async with session.begin():
                await dao.insert(row, session=session)
                await dao.update(row, label="synthetic-updated", session=session)
                assert await dao.query_by_primary_id(row.id, session=session) is row
                assert session.in_transaction()
                raise RuntimeError("synthetic rollback")
        assert await dao.query_by_primary_id(row.id, session=session) is None
        assert await session.scalar(select(SyntheticRow.id).limit(1)) is None


async def test_provider_free_dao_requires_explicit_session(package_store):
    engine, _factory, _provided_dao = package_store
    dao = BaseDao(model_cls=SyntheticRow)
    statement = dao.select_stmt()
    with pytest.raises(RuntimeError, match="explicit session"):
        await dao.fetch_one(statement)
    row = dao.create(label="synthetic-no-hidden-session", payload={})
    with pytest.raises(RuntimeError, match="explicit session"):
        await dao.insert(row)
    assert engine.pool.checkedout() == 0


async def test_shared_transaction_helpers_preserve_uncommitted_and_explicit_work(package_store):
    from app.utils.database import release_read_transaction, write_transaction

    _engine, factory, dao = package_store
    async with factory() as session:
        pending = dao.create(label="synthetic-pending", payload={})
        session.add(pending)
        with pytest.raises(RuntimeError, match="idle session"):
            async with write_transaction(session):
                pass
        assert pending in session.new
        assert session.in_transaction()
        await session.rollback()
        async with session.begin():
            with pytest.raises(RuntimeError, match="idle session"):
                await release_read_transaction(session)
            assert session.in_transaction()
