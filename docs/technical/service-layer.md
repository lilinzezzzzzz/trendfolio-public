# 后端 Service 层

HTTP 业务用例通过 Service 构造函数接收依赖。Service 接收业务参数或 Schema，不接收 FastAPI Request、Depends 或命令行参数对象。[dependencies.py](../../backend/app/dependencies.py) 声明 HTTP 用例依赖，[resources.py](../../backend/app/resources.py) 提供请求资源。[composition.py](../../backend/app/composition.py) 为 CLI 和需要独立会话的标的研究任务组装依赖。代码示例入口可看[行情服务](../../backend/app/services/market.py)和[研究工作流](../../backend/app/services/workflow.py)。

目录职责见[当前架构](architecture.md#后端目录与职责)。

## 业务分工

- `ResearchTargetService` 管理独立观察列表，不改变持仓、现金、历史行情或报告。
- `MaterialService` 按标的复用资料检查缓存，将缺失的资料交给[日线质量规则](../../backend/app/domain/materials.py)评估。`WorkflowDataService` 在资料锁内重新核对后按需采集。
- `MarketService` 校验并保存行情和日历。`TrendService` 组织单标的和批量读取，复用[趋势快照计算](../../backend/app/domain/trend_snapshot.py)。[MarketDao](../../backend/app/dao/market.py) 分批读取日线，按截止时间、采集时间和 ID 选取每只标的最近一次可见的采集记录。
- `StrategyService` 管理数据库策略目录、编辑版本和 Markdown 修订。量价采集直接绑定仓库规则与分钟证据，见[量价采集与归档](#量价采集与归档)。
- `WorkflowService` 组织版本化研究上下文、笔记和手动报告，版本和正文使用同一份策略、标的和资料清单。[上下文变化](../../backend/app/domain/research_context.py)和[三时段报告](../../backend/app/domain/session_analysis.py)由领域层计算。`ReportService` 负责账户快照报告。
- `AgentService` 保存本机 Agent 选择，绑定项目目录，并通过注入的 `AgentHarness` 读写项目会话。`CodexHarness` 承接本机 Codex 协议及会话范围校验。 [本地 Agent 适配器](codex-agent.md)
- `AgentTaskService` 由应用 lifespan 管理，保存任务与状态事件，执行任务并处理取消。普通发送和流式发送共用 `send_message`，与持久任务共用项目执行槽。任务状态、事件、会话归属和执行槽由 [AgentTaskDao](../../backend/app/dao/agent_tasks.py) 在同一会话中读写。 [Agent 任务契约](agent-tasks.md)
- `ChatService` 管理验证入口的对话轮数、互斥和超时。[临时 Codex 适配器](../../backend/app/infrastructure/agents/temporary.py) 管理独立工作目录、认证目录、客户端和临时线程。应用退出时释放进程，对话与研究和账户数据库隔离。
- `PortfolioService` 负责持仓确认、账本写入和查询，按标的批量读取未复权收盘价。[成本与估值](../../backend/app/domain/portfolio.py)沿用整数分与 Decimal。`AccountUpdates` 在账本写入提交后刷新上下文。

Agent 按用户请求执行研究并留档。标的详情向 Codex 传递单标的证据的网页入口列在[接入计划第二阶段](../plans/codex-agent.md#第二阶段-标的研究与趋势预测)。

## 量价采集与归档

CLI 和网页共用[量价用例](../../backend/app/services/intraday.py)。`VolumeRequest` 在请求开始时确定截止时间和连续竞价分钟，选取冻结上下文、计算[波段窗口](../../backend/app/domain/trading_windows.py)和采集行情均使用这组分钟。释放自动读事务后，[WindowCollector](../../backend/app/services/volume_price.py) 按请求绑定标的、上下文与采集规则。日终在连续竞价窗口之外单独核对收盘集合竞价。

- [采集规则](../../backend/app/infrastructure/volume_price/rules.py)读取标的与指数映射、份额变更和时段规则，同一份原文用于归档和计算指纹。
- [证据归档](../../backend/app/infrastructure/volume_price/archive.py)按绑定指纹加锁。命中时校验索引和文件，未命中时在锁内采集并保存。仅完整证据写入复用索引，普通日终按日更新，扩展日终按请求独立保存。
- [分钟选源](../../backend/app/services/volume_price_sources.py)分别处理标的行情与对照行情的降级。[量价计算](../../backend/app/domain/volume_price.py)共用价格和同窗比较口径，滚动窗口不跨午休，午后整段以午收为基准。
- CLI 通过 [collect_supplemental](../../backend/app/services/volume_price_supplemental.py) 关联主请求，独立采集分笔、资金流、快照和披露。历史盘中回放跳过实时快照。

## 盘中量价指标与回看

标的详情的「盘中量价与历史回看」和 [CLI 完整采集](../guides/agent-workflow.md#盘中量价与历史回看)共用 [collect_metrics](../../backend/app/services/intraday_metrics.py)。主证据 `minute-collection-v3` 的 `recent_windows` 支持 5、15、30、60 分钟。`--historical-volume` 增加各窗和开盘累计的前 5/20 日分布。`--intraday-metrics` 进一步生成 `intraday-metrics-v4` 附件，以下字段在 CLI 的 `metrics.trend`、附件的 `report.trend` 和采集 API 的 `trend` 中对应。

- `periods.since_open` 记录开盘至截止的连续竞价量价、分笔和推动能力。昨收只读冻结日线中上一实际交易日可比的原价。午后保留上午路径并单列 `morning`、`afternoon`。高低点取首次出现的分钟，同分钟内先后未知。
- `path` 逐分钟保存高、低、收、当分钟量额、当时累计 VWAP 和通达信方向金额。`high_retests` 列出同半场内的[试高对照及最早可见时间](../../strategies/analysis/volume-price/signal-evidence.md#分钟方向与再攻对照)。分笔缓存 `intraday-ticks-v2` 在同一次分笔扫描中归集分钟金额，旧缓存不混用。午休不补点，缺量后累计均价留空。`expansions` 按半场开盘起完整 5 分钟窗记录环比显著放量及其当时价格。
- `periods.60m` 只取本半场最近 60 分钟，最早在 10:30、14:00 形成。`quarter_1` 至 `quarter_4` 从该窗起点顺序拆分。起价取前一分钟收价，半场首窗取首分钟开价。缺少等长前窗只影响环比和加速度。原 `flows` 仍是截止前最近三个相邻 5 分钟段。
- `change_bp` 为带符号涨跌基点。总额、买盘、卖盘各自的每亿元读数为 `bp_per_100m_cny`、`buy_bp_per_100m_cny`、`sell_bp_per_100m_cny`。买侧用涨跌基点，卖侧取反，再除以同窗相应主动成交额（亿元）。方向按通达信聚合分笔估算，校验分页和成交分钟覆盖。缺分笔或方向不明时保留独立量价，某一侧金额为零或不足窗内最低价一手时仅停算该侧。各项缺口见对应 `*_gap`。

[换手率](../../strategies/analysis/volume-price/market-data.md#换手率的份额基准)在 CLI、附件、API 中分别对应 `metrics.turnover`、`report.turnover`、`turnover`。前 20 日同窗加上当日，需要从此前第 21 个交易日起取得份额。沪市按统计日查询，深市按标的每批最多 20 个交易日，最多并发 3 个请求，补取限时 25 秒。日终披露和完整指标按代码与统计日复用份额版本。波段起点、确认时间和覆盖日历参与附件缓存键，历史波段只扩展此前交易日的连续竞价分钟。

网页的 150 秒超时覆盖主证据和指标采集。即时 `quote_gap` 只追加到本次响应的缺口，历史回看沿用[冻结报告](../../backend/app/infrastructure/volume_price/intraday_archive.py)的状态。CLI 的完整指标回执单列报价回放，启用补充采集时由补充流程负责快照。

旧报告缺少 `trend` 或 `turnover` 时仍可读取。重新获取生成独立附件，不回写旧报告。分笔按节点、标的、日期、截止分钟及分段口径缓存，一批数据汇总全部窗口。程序只输出客观读数，不生成交易信号。

## 依赖与生命周期

HTTP 工厂通过 `Annotated[..., Depends(...)]` 声明协作者。业务服务使用具体类型，普通响应和流式错误事件共用 [HTTP 错误映射](../../backend/app/infrastructure/http/errors.py)。标的研究用例在组装时接收工作流工厂，受理和发送前分别使用任务写事务的会话复核证据。CLI 通过 `research_session` 和 `app.composition.create_services(session, settings)` 装配研究服务。量价 CLI 选定上下文后退出数据库会话，再采集分钟行情并冻结文件。

同一调用中的 DAO 和 Service 共用该调用的 AsyncSession；不同 HTTP 请求或 CLI 会话分别创建实例，不使用进程级业务单例缓存。HTTP 引擎和会话工厂由 [application.py](../../backend/app/application.py) 的 lifespan 创建并关闭，独立 CLI 引擎由 [research_runtime.py](../../backend/app/research_runtime.py) 管理。两者共用[数据库引擎与版本校验](../../backend/app/infrastructure/database.py)，[请求会话](../../backend/app/infrastructure/http/sessions.py)只负责 HTTP 应用的会话工厂和请求生命周期。

配置按调用绑定到传入的 Settings 快照及源文件路径。编辑网页策略时，Service 在 SQLite 中追加修订。日线计算参数来自 TOML，修改后的加载方式见[日线计算配置](configuration.md#日线计算配置)。

## 写入、版本与归档

数据库写入用例在 Service 内调用 `app.utils.database.write_transaction(dao.session)` 决定原子边界，底层沿用 BEGIN IMMEDIATE。金额、份额与请求幂等校验在同一事务内执行；DAO 不额外提交。调用方显式拥有的事务及未提交工作不能被隐式丢弃。网络采集前释放自动读事务，取得资料锁后重新核对可复用版本。自动采集的日线替换、行情修订号和成功记录在同一写事务内提交。写入失败时先回滚，再单独记录失败，手工导入不产生自动采集记录。

三时段报告提交前，`WorkflowService` 在配置锁内从绑定的 TOML 复核规则指纹。复核通过后，在同一写事务中区分重试和新请求。

- 已有 `request_id` 时，记录类型、时段、策略文档（含修订号）和日线计算配置必须与原报告一致。仅观察列表或行情变化时，重试返回原报告及 `created=false`。更换时段、修订策略或调整计算参数后复用原 ID，HTTP 接口返回 409。要按最新依据生成报告，须使用新的请求 ID。
- 首次提交时，写入前再次核对策略修订和包含观察范围的资料版本。依据发生变化时拒绝写入。

笔记按请求 ID 追加，校验所关联报告、上下文和待关闭计划，不把计划写成已执行交易。具体检查见 [workflow.py](../../backend/app/services/workflow.py)。

`StrategyService` 在 SQLite 写事务中核对编辑版本，通过 [StrategyDao](../../backend/app/dao/strategy.py) 追加完整 Markdown 修订并更新策略状态。

[ResearchArchive](../../backend/app/infrastructure/research_archive.py) 封装布局、证据哈希、不可变版本、文件锁和滚动上下文；Service 组织业务内容，DAO 返回已解码记录。文件与数据库不是同一个原子提交边界，已保存记录但上下文刷新失败时保留记录并明确给出警告，可手动重建上下文。报告不存在时由 HTTP 错误适配返回 404 / NOT_FOUND。

## 测试边界

测试可直接构造 Service 注入替代 DAO/provider，也可通过 FastAPI 的 dependency_overrides 替换 `get_market_provider` 或 `app.dependencies` 中的工厂。构造对象不访问网络、打开数据库或创建研究目录；实际 I/O 只在用例调用时发生。测试使用合成数据和独立临时目录，覆盖取消传播、采集失败保留、资料复用、规则冲突及账本不被研究操作改写等不变量。

数据库模型和 DAO 基础能力来自 `backend/app/utils/database`。遵循通用模型约定的业务 DAO 通过 `BaseDao(model_cls=...)` 复用审计、查询和写入能力。任务事件及执行槽使用独立的键和状态字段。所有 DAO 均使用调用方提供的 session。`app/dao/` 不再定义通用基类。写事务与读快照管理统一位于 `app/utils/database/session.py`，由 Service 显式调用。没有用户权限系统；创建与更新的审计主体均为 `system`，不推断用户身份。数据库 ID 为 UUIDv7，账本排序和快照水位独立使用业务序号，详情见[数据库契约](database.md)。
