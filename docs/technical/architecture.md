# 当前架构

本文说明应用装配、目录职责和运行边界。启动方式见[项目 README](../../README.md#安装与运行)。项目会话的使用方法见[Codex 对话](../guides/agent-workflow.md#codex-对话)。

## 单仓库，前后端分离

```text
浏览器中的 React 界面（标的中心与 ETF 趋势研究）
          │ 页面与 REST /api/v1
          ▼
FastAPI (127.0.0.1:8000)
  ├── ResearchTargetService → 独立研究观察列表
  ├── TrendService → 可解释的日线指标、趋势与数据质量
  ├── MarketService → 按观察列表校验、采集与保存行情
  │      └── 独立通达信 / AKShare 子进程及新浪 HTTP 适配（配置选源）
  ├── StrategyService → 策略列表、Markdown 文档及数据库修订
  ├── AgentService → AgentHarness → 本机 Codex 项目会话的读取、新建、续聊与中断
  ├── AgentTaskService → 持久任务、项目执行槽、显式取消和状态订阅
  ├── ChatService → 本地 Codex SDK、验证用临时会话及中断
  ├── PortfolioService → 历史账户与账本兼容，独立于研究链路
  ├── MaterialService → 本地资料有效性、缺口与复用检查
  ├── WorkflowService → 版本化研究上下文、证据与研究记录，不依赖账户服务
  │      └── WorkflowDataService → 按缺口采集，显式强制重采
  └── SQLAlchemy → SQLite / Alembic 迁移
```

量价采集由用户通过网页或 CLI 手动触发。[采集服务](../../backend/app/services/volume_price.py)从 `strategies/volume-price/` 读取映射和规则原文，按标的、交易日、时段、上下文与采集版本冻结分钟证据。判断规则和报告模板按[独立版本](../../strategies/volume-price/data/collection.md#采集与研究版本)保存，Agent 在笔记中引用本次快照。趋势预测使用同一套冻结行情与笔记机制，预测和验证各有自己的依据版本。[研究策略](../../strategies/README.md) · [存储与边界](research-context.md#存储与边界)

## 后端目录与职责

| 职责             | 当前位置与边界                                                                                                                                                  |
| ---------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 应用装配         | `backend/app/application.py` 定义工厂、lifespan、API/OpenAPI 和 SPA 装配                                                                                        |
| 基础设施         | `backend/app/infrastructure/` 封装数据库引擎、日志、文件和子进程，不反向导入应用工厂、业务服务或 Router                                                         |
| HTTP 适配        | `infrastructure/http/` 管理请求会话、中间件、错误映射和静态托管                                                                                                 |
| 通用工具         | `backend/app/utils/` 提供哈希、路径等无业务含义的工具，`utils/database/` 提供模型基类、通用 DAO、会话和事务工具                                                 |
| HTTP 与持久化    | `routers/` 绑定 HTTP 参数并调用用例，`schemas/` 定义请求和响应契约，`dao/` 负责查询与持久化                                                                     |
| 请求资源         | `backend/app/resources.py` 提供当前配置、DAO、行情适配器和研究归档依赖                                                                                          |
| 业务工厂         | `services/` 负责用例编排和事务，`dependencies.py` 装配 HTTP 用例，`composition.py` 组装独立会话与共用依赖                                                       |
| CLI 会话         | `backend/app/composition.py` 显式组装业务图，`research_runtime.py` 管理独立研究会话                                                                             |
| 业务专用基础设施 | `infrastructure/volume_price/` 管理量价规则、冻结证据和缓存，`infrastructure/agents/` 适配本机 Agent，`infrastructure/research_archive.py` 管理研究上下文与笔记 |
| 纯计算与协议     | `backend/app/domain/` 负责规则与指标，`providers/` 负责外部行情协议                                                                                             |
| 维护与迁移       | `backend/maintenance/` 执行备份、环境诊断与本地开发配置准备等维护，`backend/migrations/operations.py` 管理显式迁移操作，`development.py` 管理隔离重放与生成     |
| 可执行入口       | `entrypoints/service.sh` 为唯一服务 Shell；API 入口、维护 CLI、研究 Shell、日终发布入口和共享启动器位于 `backend/entrypoints/`；应用模块不反向导入入口          |
| 前端工程工具     | `frontend/scripts/tooling/` 管理配置读取和构建工具，`scripts/` 保留类型生成与 E2E 入口                                                                          |

日常由单 worker FastAPI 托管构建后的 SPA。Shell 管理服务并执行原生 Uvicorn，应用 lifespan 管理数据库引擎、请求会话工厂和维护锁。请求使用应用配置，研究 CLI 使用独立会话与显式配置。依赖装配、配置快照与事务所有权见 [Service 层](service-layer.md)。

迁移重放、生成和检查使用独立临时库。在线迁移要求显式校验后的目标配置，步骤见[数据库维护与迁移](../guides/database-maintenance.md)。

## 前端

前端使用 [Semi Design](https://github.com/DouyinFE/semi-design)，提供标的中心、策略中心、Codex 对话和本地设置。`src/main.tsx` 在应用入口加载 Semi Design 的 React 19 适配器，并通过 `ConfigProvider` 设置简体中文。桌面使用可折叠的 `Layout.Sider` 与 `Nav`，窄屏通过 `SideSheet` 显示侧边导航。路由切换聚焦主内容。TanStack Query 管理服务端状态，React Router 负责导航，原生表单约束与 React 草稿状态承接编辑，后端继续验证业务约束。Markdown 草稿可预览和导出，版本冲突保留本地编辑。前端不直接调用行情网站或外部模型。

`components/data-table.tsx` 使用 Semi Design 的 `Table`、`Pagination` 和空状态，列表页把页码交给 URL。窄屏表格保留列标题，并在可聚焦的表格区域内横向滚动。`Section` 组织标题与操作，`Feedback` 用 `Banner` 显示警告和错误，用状态区域提示进行中或行内状态，瞬时完成回执使用 `role="status"` 的浮层提示。添加与移出使用 `Modal`，支持键盘关闭，移出默认聚焦取消，提交中防止重复操作。本地设置提供本机 Codex 开关和项目连接检查。服务要求 API 访问令牌时，页面另显示会话令牌设置。会话令牌存于 sessionStorage，存储失败明确反馈。更新令牌取消并重置查询缓存，防止沿用旧连接数据。

`features/trends/daily/market-evidence.tsx` 在标的详情的「趋势与预测」中展示 K 线、均线、成交量和关键高低点，ECharts 按页签挂载并随容器调整尺寸。`api/research.ts` 的查询定义读取统一已收盘快照，趋势状态与预测共享资料版本；预测仅由按钮触发，数据、策略或观察范围变化后结果清除。标的详情通过同页页签切换「趋势与预测」和「行情资料」，后者按标的读取采集记录。策略目录 `/strategy` 按策略 ID 链接 `/strategy/:strategyId`。预览读取当前草稿，保存用 `expected_generation` 校验编辑版本，冲突时保留草稿。详情共用 `Breadcrumbs`，上层链接保留分页信息，当前项为带 aria-current 的文本。首页搜索使用 `q` 查询参数，输入采用 replace 导航。列表通过 `page` 保存页码，详情导航通过历史状态携带列表筛选和页码。React Router 按列表地址恢复滚动位置。标的详情位于 `/targets/:symbol`，`?tab=materials` 可直达行情资料。旧 `/data`、`/research` 跳转列表，`/data/:symbol` 跳转行情资料，`/?symbol=六位代码` 跳转对应标的趋势。

前端 `features/trends/` 按日线、盘中、本地预测和标的研究划分为 `daily/`、`intraday/`、`forecast/` 和 `research/`。`features/agent-tasks/` 管理任务回执、订阅、恢复和取消。项目对话与标的研究各自决定提交内容和回执键，只有项目对话通过 URL 恢复任务。路由页面负责 URL 与加载／异常分支，复杂的策略编辑、规则说明、资料详情和确认弹窗由同模块组件承接。`components/layout/` 管理应用布局、导航与连接状态，共享组件承接表格分页、页面错误恢复等项目约定。新页面直接从 `@douyinfe/semi-ui` 和 `@douyinfe/semi-icons` 导入通用控件与图标，项目模块之间使用 `@/`。

`api/research.ts`、`api/strategies.ts` 集中共享的业务请求、查询键与查询配置。`api/types.ts` 引用生成的 OpenAPI 类型，`api/client.ts` 统一超时、取消与错误处理。研究范围或资料变化只失效研究相关缓存，策略保存刷新对应详情和策略目录；手动重新载入先独立读取，成功后才更新详情缓存，失败保留编辑器、草稿与预览；会话切换仍取消并重置全部查询。`lib/query-client.ts` 统一查询默认策略，`lib/session-token.ts` 管理既有会话存储边界。图表配置构造与 React 展示分开，图表实例在挂载／卸载时创建和释放，均线变化更新配置。

前端 `tests/unit/` 覆盖客户端和图表，其中 `tooling/` 验证开发配置与 E2E 启动流程。`tests/reports/` 按报告类型组织生成、证据校验与发布测试。`test:unit` 递归运行 `tests/**/*.test.mjs`。

浏览器测试按功能放在 `e2e/`。[隔离入口](../../frontend/scripts/run-e2e.mjs)调用 `scripts/e2e/` 下的模块准备临时项目、构建前端、迁移数据库、导入合成基线并运行 Playwright。基线和[合成行情](../../frontend/e2e/fixtures/research-data.ts)共用[测试标的与参考价](../../frontend/e2e/fixtures/synthetic-targets.ts)。失败时保留临时目录供排查，成功时按 `testing.keep_artifacts` 决定是否保留。

Semi Design 组件模块随导入加载各自样式。`frontend/src/styles/global.css` 汇集 Web 和量价报告共用的主题变量、基础样式和工具类。仅 Web 入口通过 `web.css` 加载应用布局、折叠面板、表单操作和 Semi 控件覆盖。组件与功能样式放在各自的 CSS Module。`frontend/src/config.ts` 管理浏览器请求及查询策略。Vite 开发服务器读取独立 TOML，生产构建和后端启动只需共享的后端配置。详见[前后端配置拆分](configuration.md#前后端配置拆分)和[第三方许可](../../frontend/THIRD_PARTY_LICENSES.md)。

重新构建后，已打开的标签页可能仍引用旧资源。HTML 使用 `Cache-Control: no-cache`。页面模块加载失败时，[页面恢复逻辑](../../frontend/src/lib/page-recovery.ts)核对最新入口，确认版本变化后，在同一会话内对同一新版入口最多自动刷新一次并保留地址。未能自动恢复时，错误页提供手动重新加载入口。

### 离线研究报告

离线报告源码位于 `frontend/src/reports/`，独立于 Web 应用的功能路由。`strategies/` 维护研究方法和 Markdown 输出约定。`frontend/scripts/reports/` 下的两个 Node 入口负责生成 HTML，均以脚本所在位置定位资源，以调用者的工作目录解析输入和输出参数。

- [量价入口](../../frontend/scripts/reports/volume-price/render-report.mjs)在读取证据前和补齐后分别执行[发布校验](../../frontend/contracts/volume-price/validate.ts)。入口先[核对主证据及附件](../../frontend/scripts/reports/volume-price/evidence.mjs)，再按[指数对照策略](../../frontend/scripts/reports/volume-price/chart.mjs)准备图表。页面由 [React 报告](../../frontend/src/reports/volume-price/main.tsx)渲染，使用 `frontend/dist-report/` 的样式和脚本，Vite 和生成入口共用[产物定义](../../frontend/scripts/reports/volume-price/artifacts.ts)，支持相对路径外链及 `--inline` 单文件模式。[量价命令和输入](../../strategies/volume-price/templates/output.md#生成-html-报告)
- 发布入口和浏览器共用[量价字段契约](../../frontend/contracts/volume-price/schema.ts)，TypeScript 类型由字段规则推导。[历史读取模块](../../frontend/src/reports/volume-price/read-archive.ts)只清理读取副本中的空区块和异常来源，对超出新报告上限的有效指标卡保留展示并提示。独立复制量价 CLI 时，需保持 `frontend/scripts/reports/` 和 `frontend/contracts/volume-price/` 的相对位置。
- [趋势入口](../../frontend/scripts/reports/trend-forecast/render-report.mjs)校验预测或复核数据，将[静态页面](../../frontend/src/reports/trend-forecast/report.html)、样式和浏览器脚本合并为离线 HTML。[趋势命令和输入](../../strategies/trend-forecast/templates/output.md#生成与留档)
- [共用写入模块](../../frontend/scripts/reports/write-report.mjs)在目标目录生成临时 HTML。盘中、午间、趋势报告和未绑定主证据的手填报告只创建新文件。
- 量价入口在读取证据前用 `realpath` 解析输出文件的父目录，保留末尾文件名。即使路径中有符号链接和 `..`，证据读取、资源外链、临时文件和最终发布也使用同一真实目录。
- 匹配主证据的量价日终报告由 [Node 调用模块](../../frontend/scripts/reports/volume-price/publish-close.mjs)将临时文件和目标文件的绝对路径、证据摘要交给[后端 CLI](../../backend/entrypoints/publish_close.py)。[共享启动器](../../backend/entrypoints/backend.sh)离线运行 `entrypoints.publish_close`。该入口只处理参数与退出状态，不加载应用配置或访问数据库。[后端归档模块](../../backend/app/infrastructure/volume_price/report_archive.py)在[归档锁](service-layer.md#日终报告发布)内复核证据、保存副本并原子替换 HTML。

## 本地验证

在项目根目录安装依赖后，按改动范围选择检查。

```bash
make test
make build
uv run --directory backend ruff check .
uv run --directory backend ruff format --check .
pnpm --dir frontend lint
pnpm --dir frontend format:check
pnpm --dir frontend test:config
pnpm --dir frontend api:types:check
```

前端入口 `dev`、`typecheck` 和 `build` 会生成本地的 `frontend/src/types/api.generated.d.ts`，该文件由 Git 忽略。`typecheck:only` 直接检查已有类型。`test:e2e` 在临时目录生成类型，并使用独立的 TypeScript 配置检查同一份源码。CI 安装后端和前端依赖后，调用 `typecheck` 或 `build` 即可生成。生成工具通过后端 CLI 导出 OpenAPI，无需启动网页服务。开发服务器运行期间若 API 契约变化，可运行 `pnpm --dir frontend api:types` 刷新。`format:check` 同时检查前端、根 README、`docs/` 与 `strategies/` 下的 Markdown，以及各级 `AGENTS.md`。

```bash
pnpm --dir frontend exec playwright install chromium
pnpm --dir frontend test:e2e
```

后端进程测试和浏览器验收使用独立临时项目、合成数据和独立构建产物。需要本机监听与信号权限。`testing.keep_artifacts` 控制成功后的 E2E 截图和追踪记录，失败时保留诊断目录。后端事务及数据隔离见 [Service 层测试边界](service-layer.md#测试边界)。

## 数据库

- `baseline`：一次性持仓基准（私人来源，初始成本推算）。
- `holdings_snapshots`：用户明确确认的持仓依据，保留来源证据及历史账本水位。
- `research_targets`：独立研究标的、启用状态和修订版本，移出不删除行情或旧报告。
- `market_versions`：行情替换事务内更新的批次修订与请求范围标识，用于资料及上下文缓存失效。
- `ledger_entries`：实际成交、入出金、分红、费用；追加式；request_id幂等。
- `daily_bars`：未复权/前复权日线、来源、日期、采集时间。
- `trading_calendar`：用户核实的日历、覆盖范围、来源；不把工作日当交易日。
- `preferences`：历史投资偏好兼容数据，不进入新研究资料包或报告。
- `sync_runs`：采集成功/失败记录。
- `research_strategies` 与 `strategy_revisions` 保存目录状态和不可变 Markdown 版本。
- `research_reports`：三时段规则报告、研究笔记及历史快照，保留生成时的依据。

所有业务表通过 `app/utils/database` 采用 UUIDv7、UTC 审计列和原生 JSON；审计使用 `system`，不包含用户权限系统。Service 保持事务所有权，账本单独以递增业务序号维护快照水位，见[数据库契约](database.md)。

资金以整数“分”入账；成交均价保存十进制字符串，用Decimal计价。账户估值只用未复权价。前端浮点数只用于显示/图表。

SQLite适用于首版单用户本地应用。未来要多人/远程服务时，先补认证授权和部署隔离，再迁移PostgreSQL；不是只改连接串就宣称完成生产化。

## API边界

服务脚本、网页连接状态和令牌探测共用 `GET /api/health`，返回服务与数据库状态。应用版本见 OpenAPI 的 `info.version`。

以下业务路径具有 `/api/v1` 前缀，完整契约见[聚合路由](../../backend/app/api.py)和生成的 OpenAPI。

`GET/POST /research-targets`、`DELETE /research-targets/{symbol}`；
`GET /portfolio`、`POST /portfolio/initialize`、`GET/POST /ledger`；
`GET /market/{symbol}/research`、`GET /market/{symbol}/forecast`、`GET /market/{symbol}/bars`、`POST /market/{symbol}/sync`、`POST /market/{symbol}/import`、`POST /market/{symbol}/import-csv`；
`GET /trends`、`GET/PUT /calendar`、`GET/PUT /preferences`；
`GET /export`、`GET/POST /reports`、`GET /reports/{id}`、`GET /sync-runs`。

策略列表、文档修订和归档接口见[策略中心技术设计](research-strategy.md)。手动准备上下文和留档见[Agent 工作流](../guides/agent-workflow.md)。

`GET/PUT /agent/connection` 读取和保存本机 Codex 选择，项目目录由后端绑定到当前 Trendfolio 仓库。`GET /agent/conversations` 在 Codex 侧按目录筛选和分页。`GET /agent/conversations/{conversation_id}` 在校验项目与账户范围后分页读取可见消息。`POST /agent/messages` 在同一本机 Codex 会话库中新建持久会话或按 ID 续聊，返回整轮回复。网页使用 `POST /agent/messages/stream`，以 `application/jsonl` 接收带消息 ID 的文本增量和完整消息，最后收到完成或失败事件。浏览器断开时，后端中断本轮 Codex 并释放发送锁。设置保存在数据目录的 `agent-connection.json`，会话正文由 Codex 保存。

`POST /chat/messages` 接收临时入口 `/chat/temporary` 的手动输入及可选的对话 ID，返回本轮文本与对话 ID。后续请求携带该 ID 继续同一临时会话。服务一次处理一条消息，浏览器断开时中断相应的生成。

`GET /sync-runs` 可按六位 ETF 代码 `symbol` 筛选，按创建时间与记录 ID 倒序返回最近 30 条。不传代码时读取全局记录。逐项更新行情通过 `POST /workflow/materials/prepare` 发起，交易日历供观察列表共用。`GET /workflow/materials` 和补取响应中的库存都提供 `scope_revision` 与按标的索引的 `collection_revisions`。观察范围修订变化时，所有趋势快照都需要重新核实。采集版本独立于行情版本，连续采集失败也会触发对应标的的记录与趋势刷新。这两个字段只用于网页库存同步，不改变已冻结的研究上下文。

启用接口文档时，可在配置指定的路径查看 OpenAPI，默认交互入口为 `/docs`。前端类型由 OpenAPI 生成，可用 `pnpm --dir frontend api:types:check` 核对。

观察列表驱动行情采集、趋势页和手动研究，未初始化账户也能使用。研究不读取个人账户。历史持仓和账本保留在本地，由兼容 API/CLI 承接。研究保留依据时点和版本；历史报告及笔记不能当作当前有效结论。

## 研究与执行入口

网页标的详情的预测由 [TrendService](../../backend/app/services/trend.py) 读取已收盘的本地日线并执行[趋势外推](trend-analysis.md#本地趋势预测)。仓库策略由具备文件和终端权限的 Agent 按次执行。网页项目会话负责文本交流，标的详情直接交接研究证据的进度见[Codex 接入计划](../plans/codex-agent.md#第二阶段-标的研究与趋势预测)。

## 官方参考

- React build from scratch: https://react.dev/learn/build-a-react-app-from-scratch
- Vite: https://vite.dev/guide/
- TanStack Query: https://tanstack.com/query/latest/docs/framework/react/overview
- [Semi Design 快速开始](https://semi.design/zh-CN/start/getting-started)
- [Semi Design React 19 适配](https://semi.design/zh-CN/ecosystem/react19)
- ECharts: https://echarts.apache.org/en/index.html
- FastAPI CORS: https://fastapi.tiangolo.com/tutorial/cors/
- SQLAlchemy: https://docs.sqlalchemy.org/en/20/
- Alembic: https://alembic.sqlalchemy.org/en/latest/tutorial.html
- AKShare ETF: https://akshare.akfamily.xyz/data/fund/fund_public.html
