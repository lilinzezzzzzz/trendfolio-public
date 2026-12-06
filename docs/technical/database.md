# 数据库契约

应用使用 SQLAlchemy AsyncEngine / aiosqlite。Python 实际链接的 SQLite 至少为 3.51.3，此完整性基线同时用于 WAL 和 DELETE。备份、恢复与迁移步骤见[数据库维护与迁移](../guides/database-maintenance.md)。

## 运行与维护边界

连接、会话、模型基类、审计、原生 JSON 和通用 DAO 统一复用 [backend/app/utils/database](../../backend/app/utils/database/__init__.py)。源码从 `agent-backend` 提交 `045fdb5f4592fa332f17a269a56c5c8c9abd7808` 引入，随本项目保存，不依赖其他本地 checkout。本地补充文件 SQLite 的连接池参数和 `sqlite_begin_mode=IMMEDIATE` 事务选项，移除用户上下文推断和历史双重编码 JSON 的读取回退。应用层负责路径保护、SQLite 完整性基线、WAL/持久化级别、迁移版本检查和维护锁。

所有业务表采用 UUIDv7 主键；审计及业务时间使用 naive UTC `DateTime` 存储，API 输出带 `+00:00` 的 ISO 时间，网页显式按北京时间显示。交易日仍独立保存为市场日期，金额继续使用整数分和十进制字符串。JSON 对象保存为原生 JSON，不在文本列中再次编码。

当前没有用户、角色或权限系统。所有应用写入使用 `system` 审计主体，`creator_id` / `updater_id` 为空，不读取请求头或上下文来猜测用户身份。观察列表移出使用 `deleted_at`，重新加入恢复原 UUID 并增加修订；账本、持仓快照、初始基准和研究记录保持追加语义，通用更新及软删除接口拒绝改写它们。

`ledger_entries.sequence` 是独立递增业务序号，`holdings_snapshots.covered_ledger_sequence` 保存确认水位；二者不依赖 UUID 排序。序号分配与写入必须在同一个 `BEGIN IMMEDIATE` 事务中完成。通用 DAO 只有 `app/utils/database/dao.py` 中的 `BaseDao`。业务 DAO 通过 `BaseDao(model_cls=...)` 组合各模型的 CRUD，执行时显式传入 `session`；无需异常 provider 或另一层基类。Service 用 `write_transaction(dao.session)` 定义写事务，用公共读快照函数释放或刷新自动读取；不配置 provider 的 DAO 缺少显式 session 时直接报错，不会隐式创建或提交另一事务。

应用启动只检查数据库存在和 Alembic 版本，不建库或自动升级。普通连接使用 `mode=rw`，缺失数据库在首次连接和重连时均拒绝静默创建。连接保持外键、有限锁等待、配置的日志和持久化级别，并由 SQLAlchemy 显式发出 BEGIN；Service 写事务保留 `BEGIN IMMEDIATE`，防止并发读改写破坏账户约束。

每个应用在 lifespan 中发布自己的 Session 工厂，每个请求独占 AsyncSession。退出时先清除工厂，再关闭引擎，最后释放数据库旁的维护锁；未初始化或已清理的请求依赖明确报错。CLI 研究使用独立会话，不依赖 HTTP 工厂。应用与 CLI 保留显式 Settings 注入，各应用配置不相互覆盖。

服务与 `db-upgrade` 共用数据库文件锁，运行期间不要删除锁文件；服务管理本身不加锁。维护前先停止所有数据库使用者，锁不能证明其他工具已经停止。

## 策略文档

迁移 `0006` 新增策略目录与 Markdown 修订两张表，并写入内置日线文档。`0007` 在同一套表中增加「60 日对数趋势外推」及其初始修订。策略更新和历史版本的事务语义见[策略存储设计](research-strategy.md#保存与历史)。

## UUID 与原生 JSON 升级

`0005` 在独占连接的事务中把全部业务表切换到新模型，不提供旧整数 ID、旧字段或旧类型的运行时别名。升级保留业务记录、数值和市场日期，统一时间为 UTC；旧账本 ID 转为业务序号，快照水位随之保留，研究笔记、报告和账本 JSON 内声明的逻辑引用转换为新 UUID。用户正文不做字符串替换。历史文件不重写，也不建立旧 ID 到新接口的兼容查询。

转换按批次处理，通过临时身份映射表校验引用。缺失引用、非法时间或无效 JSON 会使升级回滚，原表与版本保留。原有创建时间和更新时间被保留并归一到 UTC；旧表缺少创建时间时，以该记录已有的确认、采集或更新时间初始化审计时间，这不代表重新核实了历史创建时刻或操作者。迁移审计主体只标为 `system`。

该 revision 包含在线数据转换，需连接真实目标的显式迁移入口，不能只生成离线 DDL 后直接套用。UUID 身份转换不支持降级；恢复依赖升级前已校验的备份。不要为了跳过转换直接重建日常库或修改旧 revision。
