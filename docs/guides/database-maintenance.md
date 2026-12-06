# 数据库维护与迁移

从项目根目录执行命令，先准备后端依赖。默认数据库为 `.data/trendfolio.sqlite3`，备份为 `private/backups`，具体位置以所选完整 TOML 为准。维护前确认 Python 实际链接的 SQLite 满足[数据库契约](../technical/database.md)中的版本要求。

```bash
uv run --directory backend python -c 'import sqlite3; print(sqlite3.sqlite_version)'
```

## 备份、升级与恢复

升级包含 `0005` 时，先核对[UUID 与原生 JSON 升级约定](../technical/database.md#uuid-与原生-json-升级)。

已有库升级前，先用与当前迁移版本匹配的代码停服并备份；在引入新 revision 之前完成，因为备份校验要求库版本与代码一致。新建空库跳过备份。以下是维护操作，执行前核对配置目标：

```bash
sh entrypoints/service.sh stop
uv run --directory backend python -m entrypoints.cli --config configs/app.toml db-backup
# 引入并审查新迁移、完成临时验证后，确认其他数据库使用者也已停止
uv run --directory backend python -m entrypoints.cli --config configs/app.toml db-upgrade
sh entrypoints/service.sh start --config configs/app.toml
```

备份使用 SQLite Backup API，包含已提交的 WAL 数据；独占创建 0600 新文件，校验完整性与迁移版本，不覆盖已有快照。文件名保留数据库名、UTC 时间和完整 UUIDv7。取消后等待已提交的复制结束，关闭连接并删除未返回的文件，继续传播取消。`db-backup` 不自动停服或取得维护锁，命令成功不代表服务已停止。不要在运行中仅复制主库或手工删除 WAL/SHM。

恢复前停服并按需备份当前库。校验候选快照的完整性、版本和必要记录，复制到新的数据目录，保持配置指定的数据库文件名；选择指向副本的完整 TOML，审查必要迁移后再启动。保留原库，确认副本可用后另行决定旧文件处理。

## 隔离迁移开发

| 命令                            | 作用                                                          |
| ------------------------------- | ------------------------------------------------------------- |
| `db-check`                      | 在独占临时库执行 base → head，再比较 ORM metadata；不生成文件 |
| `db-revision -m "说明"`         | 重放历史并自动生成候选 revision；无差异时不生成空文件         |
| `db-revision --empty -m "说明"` | 重放历史后生成手写模板，用于回填或自动比较未覆盖的变更        |
| `db-upgrade`                    | 显式升级所选 TOML 的真实数据库，需遵守停服与维护锁边界        |

```bash
uv run --directory backend python -m entrypoints.cli --config configs/app.toml db-check
uv run --directory backend python -m entrypoints.cli --config configs/app.toml db-revision -m "add research field"
uv run --directory backend python -m entrypoints.cli --config configs/app.toml db-revision --empty -m "backfill research field"
uv run --directory backend alembic heads
uv run --directory backend alembic history
```

`--config` 放在子命令前。`db-check` 和 `db-revision` 只在 `testing.temporary_directory` 下创建独占子目录，成功或失败都清理；不连接日常数据库、日志、备份或研究文件，也不重新绑定业务配置。临时目标仍经过源码与私有路径保护。迁移执行的是可信 Python 代码，不是脚本沙箱；版本脚本必须只通过 Alembic 连接处理数据库。

`migrations/operations.py` 管理目标、head 与显式升级，`development.py` 管理临时重放/检查/生成，`env.py` 必须取得明确的绝对 `database_path` 及已校验的 Settings；缺失时拒绝在线执行，不回退日常库。只查看 heads/history 不需要在线目标。多个 head 时拒绝开发检查与生成，先审查分叉，不使用 stamp 掩盖问题。

## 审查与验证

已发布的迁移保留原文，模型变化通过新增迁移交付。业务表和模型模块须由 `app/models/__init__.py` 完整导出，避免漏导入被误判为删表。

生成结果只是候选，必须审查重命名被误判为删列/加列、非空与唯一约束、类型变化、数据保留和 SQLite batch 重建后的索引及关系。当前自动比较启用类型比较，未启用服务端默认值比较；CHECK、数据回填等不能只依赖自动生成。命名约束应采用明确且稳定的名称，保留现有约束兼容性。

新迁移需在临时库从真实前序版本构造合成旧记录，升级后断言标识、数量、关键值、回填和新约束，并验证重复升级。降级仅在临时库验证；有损回填或删列不能承诺恢复原数据，应明确拒绝不支持的降级并使用已校验快照恢复。

```bash
uv run --directory backend pytest tests/test_migrations.py tests/test_database.py tests/test_async_database.py tests/test_database_adoption.py tests/test_database_package.py
```

`db-check` 只证明当前环境可从空库重放历史，并在 Alembic 比较能力内与模型一致；不证明日常库无漂移、旧数据转换正确或降级无损。真实历史重放与合成迁移机制测试分别维护。
