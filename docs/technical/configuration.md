# 配置约定

默认配置为 [`configs/app.toml`](../../configs/app.toml)。服务、维护和研究命令可显式选择另一份完整 TOML。Python 使用 Pydantic 严格校验，Node 工具复用校验结果。各字段都须显式填写，`0`、`false` 和空列表按各字段契约处理。环境变量 `APP_CONFIG_FILE` 只选择服务使用的文件。

| 分组          | 职责                                                                  |
| ------------- | --------------------------------------------------------------------- |
| 根配置        | 数据/备份/前端位置、托管、SQLite 等待、行情补取时限、Host/Origin 边界 |
| `application` | 标题、版本、文档开关与路径                                            |
| `service`     | 监听地址、端口与启动/停止等待期限                                     |
| `database`    | SQLite 日志模式、持久化和异步连接池                                   |
| `logging`     | Loguru、轮转与请求日志                                                |
| `security`    | API令牌；显式空串表示不启用令牌校验                                   |
| `testing`     | 临时位置、浏览器、视口、超时、并发和诊断保留                          |
| `research`    | 行情、重试、私人留档、手动报告窗口与近期笔记数量                      |

研究配置位于`[research]`，只提供手动研究。文件锁等待使用显式的`research.storage.lock_poll_seconds/lock_timeout_seconds`。幂等、资金精度、单worker和未收盘日线排除等完整性规则留在代码中。

## 行情数据源与接口

当前配置使用 `research.version = 7`。行情来源标识为 `tdx`、`eastmoney` 和 `sina`，日线与午间单点快照的东方财富适配器使用 AKShare。完整配置须包含所有来源连接参数，包括暂未选用的来源。

| 分组                              | 职责与校验                                                                                          |
| --------------------------------- | --------------------------------------------------------------------------------------------------- |
| `research.data.daily`             | `source` 仅支持 `tdx/eastmoney`；历史自然日范围、单次完整采集预算、重试次数和退避；失败保留既有数据 |
| `research.data.intraday`          | 主来源支持 `eastmoney/sina`；备用为另一来源或 `none`，禁止主备相同；主备共用一次总预算              |
| `research.data.sources.eastmoney` | AKShare 日线与一分钟接口白名单，以及单个适配子进程的执行预算                                        |
| `research.data.sources.sina`      | 报价接口、URL 模板、Referer 与 HTTP 连接/读取超时                                                   |
| `research.data.sources.tdx`       | MAC 日线接口、1–3 个不重复 IPv4/端口节点、TCP 连接/握手/读取超时                                    |

同花顺查询与研究补充证据配置位于 `[research.data.sources.hithink]`。自定义完整 TOML 需从 [app.toml](../../configs/app.toml) 补入该分组。默认凭据路径 `configs/app.credentials.toml` 相对于项目根解析，也可显式指定绝对路径或以 `~/` 开头的用户路径。

首次配置时，将[空白凭据模板](../../configs/app.credentials.example.toml)复制为 `configs/app.credentials.toml`，设置权限为 `0600`，再填写 `[hithink]` 下的 `api_key`。本机凭据文件由 Git 忽略。新增服务按独立顶层分组管理。官方工具的用户级 `credentials.env` 独立维护，不会自动读取或同步该 TOML。

仅在 `enabled = true` 且手动查询或[补取研究资料](research-context.md#同花顺补充证据)需要访问同花顺时读取项目指定的密钥。启动和构建不读取密钥。凭据路径解析后不得指向前端公开目录或其内部文件，即使关闭前端托管也会校验。服务认证继续使用 `app.toml` 的 `security.api_token`。

从项目根目录运行以下命令，每次查询一个完整场内代码，结果以 JSON 输出。

```sh
uv run --directory backend python -m entrypoints.cli hithink snapshot 588170.SH
uv run --directory backend python -m entrypoints.cli hithink nav 588170.SH
uv run --directory backend python -m entrypoints.cli hithink daily 588170.SH
uv run --directory backend python -m entrypoints.cli hithink compare 588170.SH
```

- `snapshot_time` 是上游快照时间，休市期间也可能更新，不能据此确定最后成交时间。`nav_date` 是最新单位净值和复权净值的适用日。
- `daily` 按北京时间 15:15 截止规则查询最近 14 个自然日的前复权日线。`compare` 额外调用当前日线主源，按日期精确核对开高低收，成交量保留各源原值。仅当有共同日期、日期集合相同且所有价格相等时，`prices_match` 才为真。命令成功只表示查询和计算完成，双方同时缺少的交易日无法由比对发现。
- 同花顺请求指纹只包含接口地址和查询参数。以上独立命令只输出 JSON，不入库，不拼接主源 raw 日线，不改变研究上下文和缓存。请求失败时检查错误阶段、HTTP 状态或业务码，限流或临时故障按配置有限重试。

当前日线选用通达信，午间选用东方财富并允许新浪备用。以下是在现有完整 TOML 中选择来源的字段示例，其余必填字段仍保留：

```toml
[research.data.daily]
source = "tdx"  # 改为 eastmoney 即使用东方财富日线

[research.data.intraday]
source = "eastmoney"
fallback_source = "sina"  # none 表示失败后不尝试其他来源
```

新浪也可以作为午间主来源，`fallback_source = "eastmoney"` 或 `"none"`。备用只在主来源请求失败或报价校验失败时使用，返回结果写明实际来源、切换原因与时间戳。日线始终使用显式选择的一个来源，失败不跨来源静默替换。

### 来源连接与实际调用

- `sources.eastmoney.daily_interface = "fund_etf_hist_em"`、`intraday_interface = "fund_etf_hist_min_em"`。接口经白名单校验后传给 AKShare 子进程。单次执行同时受来源 `timeout_seconds` 和日线／午间预算约束，取更小值。
- `sources.sina.interface = "hq_quote"`。`url_template` 须且只能包含一个位于路径的 `{symbol}`，实际请求替换为 `sh/sz` 加六位代码；`referer` 实际发送到上游。URL 与 Referer 只接受不含认证、查询参数、片段、空白或控制字符的 HTTPS 地址。修改 URL 仅改变此报价协议的目标，不会适配其他响应格式。
- `sources.tdx.interface = "tdx_mac_daily"`。通过显式节点 TCP 连接读取原生 raw/qfq，不读取 SDK 的节点环境变量或启动测速、缓存、定时任务、全市场小数位同步。网络失败可按配置顺序换节点，未完成的整批数据丢弃，两种复权口径不得跨节点拼接。

日线 `daily.timeout_seconds` 是一次完整 raw/qfq 采集的进程预算；重试次数及退避位于同一日线分组。午间 `intraday.timeout_seconds` 是主来源及备用来源共享的总预算，切换不重新计时；达到预算或调用方取消时会清理采集子进程或 HTTP 请求。来源连接超时控制各自底层操作，不会延长数据类型的预算。

通达信 MAC 单页最多 700 条。按偏移取完整窗口，核对报文身份、长度、日期推进和成对日期，过滤当日未收盘及窗口外数据后再保存。ETF 价格保留六位小数以消除 float32 尾差，成交量保留“股”单位；来源记录包含客户端版本、节点及 `volume_shares`。东方财富的成交量为“手”；切换日线来源时整段重取，不能拼接不同来源或复权批次，也不能直接比较跨来源的绝对成交量。

[通达信 MAC 路由及复权说明](https://openbot-coder.github.io/pytdxdata/internals/routing/)与 [AKShare 接口文档](https://github.com/akfamily/akshare/blob/main/docs/data/fund/fund_public.md)说明相应协议与字段口径。公开节点可能延时或失效，取数仍须经过已收盘日期与日历完整性校验。

量价 CLI 优先用通达信节点取 ETF 连续分钟行情与竞价分笔，按[分钟选源规则](service-layer.md#分钟行情来源)降级至东方财富。标的映射和指数备用名单随仓库策略维护。应用午间单点快照的主备选择只控制快照。[量价采集口径](../../strategies/volume-price/data/collection.md#手动采集一个时段)

### 缓存与手动触发

日线和午间缓存分别按有效请求参数计算指纹：修改日线来源、历史范围或通达信节点会使日线批次失效；修改午间主备来源或实际使用的接口/URL/Referer 会使快照失效。修改午间设置或未使用来源的连接配置不触发日线重采；重试预算变化不改写健康数据。单纯重排配置分组也不改变既有日线批次身份，历史报告和证据保持原文。

采集、上下文准备、报告和笔记继续全部手动触发。服务启动只提供页面/API，不取行情；页面无周期轮询。`research.slots.*.window_start/deadline` 仅校验手动报告的有效时段，不负责执行计划。CLI 下次启动读取新配置，常驻服务修改后需重启；前端公开参数修改后需重新构建。

## 日线计算配置

`research.strategy` 保存日线计算配置，更改 TOML 后重启服务。网页[策略中心](research-strategy.md)管理数据库中的 Markdown 研究文档。

## 升级自定义配置

已有 v7 自定义文件若缺少 `[research.data.sources.hithink]`，请复制 [app.toml](../../configs/app.toml) 中的完整同名分组。保留 `research.version = 7`，无需创建或填写密钥即可启动。

从 v6 升级研究配置时，将 `[research.rules]` 改为 `[research.strategy]`，保留原参数并设置 `research.version = 7`。更早版本以当前完整示例为模板迁入仍适用的值。停服后更新自定义文件，以新版服务入口校验并启动。

## 服务运行

`[server]` 已删除，完整自定义文件须移除此分组。监听地址与端口由 `[service]` 的 `host`（RFC 1123 主机名或无方括号 IP 字面量，不含端口与 `%` zone ID）和 `port`（1–65535）配置，本项目默认监听 `127.0.0.1:8000`。其余 Uvicorn 参数固定在 `entrypoints/service.sh`：单 worker，优雅关闭等待为 10 秒，Keep-Alive 为 5 秒，backlog 为 2048，并发不限。隔离测试在临时 TOML 中覆盖 `service.host` / `service.port`。

`[service]` 必填 `host`、`port`、`startup_timeout_seconds` 和 `stop_timeout_seconds`（等待期限均为正秒数）。Shell 分别用它们等待启动就绪和目标进程退出。停止预算独立于 Uvicorn 的请求等待窗口。预算较短时，`stop` 可能先返回超时失败，服务进程仍继续关闭。旧 `service.pid_file` 和 `logging.bootstrap_filename` 仍被拒绝。

服务入口是 [`entrypoints/service.sh`](../../entrypoints/service.sh)，依赖 `jq`、`ps`、`stat`、`lsof`、`curl` 和 `nohup`。日常命令见[项目 README](../../README.md#服务管理)。操作者负责串行启停。`start/run` 先检查已有实例，匹配时返回 `0`，其余情况下才加载所选配置。`status/stop` 使用运行记录，独立于 TOML 和 Python。`restart` 先校验目标配置，失败时保留旧实例，停止成功后才启动。重启默认选择 `configs/app.toml`，自定义配置需显式传入，重启期间应保持配置文件稳定。

`.run/instance.json` 保存格式 3 的运行记录，通过 `.run/instance.json.pending` 原子更新。运行文件为当前用户所有、权限 `0600` 的常规文件。应用日志默认写入 `logs/app.log`，后台启动输出追加到 `.run/console.log`。后台使用 `nohup`，新进程组仍在原会话中。前台 `run` 透传 Uvicorn 的信号和退出结果。

实例身份由 PID 和系统启动时间共同校验，健康检查同时核对监听进程与 HTTP 响应。`stop` 对核对通过的实例发送 SIGINT 并等待退出，超时时以失败结束。运行中应保留实例记录和数据库维护锁，丢失实例记录会削弱重复启动保护。使用旧格式实例时，先通过对应版本的入口停服再升级。

`status` 的退出码 `0`、`1`、`3` 分别表示健康、失败或未就绪、已停止。管理命令参数错误返回 `2`，收到 SIGINT 或 SIGTERM 时分别返回 `130` 或 `143`。完整约定见[项目服务管理契约](../../entrypoints/AGENTS.md#双项目服务管理契约)。

### Vite 开发

Vite 开发服务器默认从 [`frontend/configs/vite.toml`](../../frontend/configs/vite.toml) 读取监听与代理配置。默认开发地址为 `http://127.0.0.1:5173/`，`/api` 代理到 `http://127.0.0.1:8000/`。

同时运行本地后端时，先停止已运行的实例，运行 `make dev-config`（调用 `python -m entrypoints.cli prepare-dev-config`）生成被 Git 忽略的 `configs/app.dev.local.toml`（自动将 `serve_frontend` 设为 `false`），再在两个终端分别运行 `make dev-api` 和 `make dev-web`（或 `pnpm --dir frontend dev`）。也可用 `make doctor` 只读核对工具链及前后端配置一致性。

自定义开发监听或代理时，将默认 Vite TOML 复制为 `frontend/configs/vite.local.toml`，从项目根目录运行下方命令。`TRENDFOLIO_VITE_CONFIG_FILE` 接受绝对路径或相对项目根的路径，仅在启动 Vite 开发服务器时使用。两个 `.local.toml` 文件均由 Git 忽略。

```sh
TRENDFOLIO_VITE_CONFIG_FILE=frontend/configs/vite.local.toml pnpm --dir frontend dev
```

开发配置的 `host`、`port`、`proxy_target`、`strict_port` 和 `change_origin` 都是必填的顶层字段。端口必须为 1–65535 的 TOML 整数，代理目标须为不含凭据的绝对 HTTP(S) URL，且不得使用端口 0。`strict_port` 必须为 `true`，`change_origin` 接受显式 `true` 或 `false`。额外字段会导致 Vite 启动失败。

代理目标变化时，在本地 Vite TOML 更新 `proxy_target`。Vite 页面地址变化时，在后端本地 TOML 的 `allowed_origins` 更新对应来源，保留其他有效来源。Vite 自身的 Host 检查继续使用公开 `configs/app.toml` 的 `allowed_hosts`。

## 前后端配置拆分

- `configs/app.toml` 维护后端运行参数、应用标题与版本以及 `[testing]`。Vite 构建和 E2E 复用 Python 校验，浏览器仅接收应用标题与版本。生产构建和后端启动均无需 `frontend/configs/vite.toml`。
- [`frontend/src/config.ts`](../../frontend/src/config.ts) 维护请求时限、查询缓存、刷新和读取重试策略，时间单位为秒。[QueryClient](../../frontend/src/lib/query-client.ts) 将写操作的自动重试次数固定为 0。网页行情补取和资料状态刷新共享后端的 `material_prepare_timeout_seconds`，随附配置为 81 秒，浏览器请求时限为 90 秒。
- [主题变量](../../frontend/src/styles/tokens.css) 维护 Semi Design 主色和圆角。组件专用字号和字体放在对应 CSS Module 中，例如[预测卡片](../../frontend/src/features/trends/forecast/trend-forecast.module.css)和[策略编辑器](../../frontend/src/features/strategies/strategy-detail-page.module.css)。

迁移自定义旧配置时，从每份在用的后端 TOML 移除 `[client]` 和 `[vite]`。将 `[client]` 中请求时限和读取策略的自定义值迁入 `frontend/src/config.ts`，将 `[vite]` 的五个字段迁入 `frontend/configs/vite.local.toml` 顶层。在后端 TOML 补充 `material_prepare_timeout_seconds`。此前自定义过请求时限的项目，可按旧的 `request_timeout_seconds × 0.9` 设置此值以保留原服务端期限。旧分组按未知字段拒绝。

修改当前使用的 Vite TOML 后重启 Vite。修改后端运行参数后重启后端。修改前端源码或 CSS 后重新构建生产包。修改应用标题或版本后，重启后端和正在运行的 Vite 开发服务器，同时重新构建生产包。

## Agent 任务

`agent_task_codex_version` 和 `agent_tasks_enabled` 是可选的根字段。启用新任务前，在隔离环境完成运行时验收，将前者设为 App Server 初始化回执中的精确版本，再将后者设为 `true`。应用按 `PATH` 选择 App Server，连接时比对其版本与账号范围。默认使用兼容网页发送。

将 `agent_tasks_enabled` 设为 `false` 后按服务契约重启，可在当前数据库 revision 中切回旧网页发送。保留已验收的版本配置，使原范围仍可查询任务和复核遗留执行占用。执行状态未确认的项目仍返回忙碌。 [任务验收与回退](../plans/agent-tasks.md#四验收与回退)

`agent_target_research_enabled` 是独立的根字段，默认关闭。Agent 任务和标的研究同时启用时，标的详情使用 Codex 研究作为默认预测入口。将标的研究开关设为 `false` 后按服务契约重启，暂停新研究提交并恢复默认的本地趋势外推。任务订阅和原版本证据继续可读。 [网页标的研究](../guides/agent-workflow.md#网页标的研究)

## 存储与配置边界

本地数据库为 `.data/trendfolio.sqlite3`，研究资料为 `private/workflow`，备份为 `private/backups`；均不纳入 Git。配置严格拒绝缺项、未知字段和错误类型，相对路径以项目根解析；源码、公开构建、数据、备份、日志和研究私有路径保持双向隔离。根目录 `strategies/` 纳入源码路径保护。量价证据默认写入 `private/volume-price/`，缓存写入工作流目录。临时迁移目标也执行路径校验。

维护入口为 `python -m entrypoints.cli`。服务启动时 `APP_CONFIG_FILE` 只选择完整 TOML，不覆盖任何字段；维护和研究 CLI 显式选择 --config，不从环境、`.env` 或旧 JSON 补值。后端通过固定的 `settings` lazy_proxy 读取配置：创建、导入和 repr 不读 TOML，首次属性读取由 `get_settings()` 加载并缓存真实 Settings；`bind_settings(real_settings | None)` 绑定或清空进程默认缓存，返回旧值供恢复，拒绝代理和未校验对象。`load_settings(path)` 独立校验文件，不读写缓存。`use_settings()` 继续为请求和 CLI 提供作用域覆盖，退出恢复，代理在并发作用域中读取各自配置；应用仍保留显式 Settings 注入和独立配置。API 入口通过 getter 获得真实对象，真实类型检查及序列化也使用 getter 或 loader，不对代理做赋值、删除或特殊协议操作。维护导出掩码业务令牌，服务导出仅含配置来源、监听地址与端口、健康检查地址、日志路径与两个等待期限。

数据库维护锁独立于服务管理，运行服务与显式升级共用数据库旁的 `.sqlite3.lock`，连接关闭后释放；维护前先停止全部数据库使用者。备份和迁移开发见[数据库维护与迁移](../guides/database-maintenance.md)。策略文档保存后立即可读。

PATH、包缓存、浏览器安装位置属于工具环境。测试使用完整合成 TOML，隔离数据、研究、日志、前端及服务状态；E2E 在临时项目完成构建与迁移，不使用日常 `.run/`、`.data/` 或前端产物。
