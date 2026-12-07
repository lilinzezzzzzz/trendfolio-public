# P0 本地 Codex Agent 接入计划

Trendfolio 已支持绑定本地项目，在同一本机会话库读取、新建及继续对话。服务端任务和状态订阅已通过独立验收，网页标的研究已接入同一任务链路。Codex 管理登录与会话持久化。 [迭代路线](roadmap.md) · [Agent 任务实施计划](agent-tasks.md)

## 已验证的独立网页对话

- [x] 新增独立文本对话和手动发送、停止及新建入口。SDK 使用依赖锁定的本机 Codex 运行时，认证保存在 Trendfolio 专用的 Codex 目录。[安装与登录](../guides/agent-workflow.md#codex-对话)
- [x] 通过替身验证同页追问复用临时会话。首版每个服务实例保留一个对话，重新打开页面可发起新对话。对话输入为用户手动提交的消息，后端在空目录中运行，关闭命令执行、网页搜索与连接器。
- [x] 在已授权的本地 Codex 账户上，经 Trendfolio Chat API 发送两条合成消息。两轮均收到回复，追问复用了会话并正确返回第一轮的合成代号。验证使用独立临时数据库。

上述验收针对 Trendfolio 专用的会话目录。验证用的临时对话保留在 `/chat/temporary`。[临时网页对话](../guides/agent-workflow.md#临时网页对话)

## 第一阶段 绑定项目和读取会话

- [x] **验证会话来源。** 通过本机 Codex App Server 的只读列表读到桌面 App 中一条已知的 Trendfolio 会话，隔离的 Trendfolio API 也返回了同一会话 ID 和标题。用户确认深链接打开同一条会话。验收使用 macOS 上的 Codex CLI `0.171.0-alpha.13` 和桌面 App `26.1117.41037`。[Codex App Server](https://learn.chatgpt.com/docs/app-server) · [桌面 App 深链接](https://learn.chatgpt.com/docs/app/commands#chats)
- [x] **在本地设置绑定项目。** 「本机 Codex」开关即时保存，启用后检查项目会话是否可读。项目目录使用当前 Trendfolio 仓库的规范化绝对路径。首次使用时在 Codex App 的本地项目中添加现有目录，之后复用该项目。连接不可用时显示原因，并提供重查和打开 App 的入口。[Codex 本地项目](https://learn.chatgpt.com/docs/projects#use-local-projects-for-folders-and-codebases)
- [x] **按绑定路径读取。** 后端以 `thread/list(cwd=...)` 在分页前做精确匹配，并复核返回行的工作目录。首版范围包含同目录的独立会话。测试覆盖相同前缀的相邻目录、子目录和临时会话的排除。严格按 App 项目归属筛选、纳入子目录或 Git worktree 仍待扩展。[会话列表与过滤](https://learn.chatgpt.com/docs/app-server#list-threads-with-pagination--filters)
- [x] **列出并打开会话。** 网页展示标题和更新时间。点击标题查看网页会话，也可通过深链接在 Codex App 中打开同一条会话。浏览器验收覆盖设置保存、检查连接、深链接及刷新。重建隔离服务实例后，保存的设置和匹配的桌面会话仍可读取。[桌面 App 会话链接](https://learn.chatgpt.com/docs/app/commands#chats)

遇到会话来源或过滤问题时，可在本地设置停用会话列表。已有桌面会话由 Codex App 保管。

### 网页新建与续聊

- [x] 读取绑定项目的持久会话正文并分页显示用户与 Codex 的文本。真实读取使用已有 Trendfolio 会话，越界测试覆盖从其他目录读取正文和发送消息的请求。
- [x] 网页手动发送可在同一本机 Codex 会话库中新建或续聊，保留桌面打开入口。用隔离测试验证持久会话的 `thread/start` 和同 ID 的 `thread/resume`，并验证项目根目录下的受限会话可以启动。
- [x] 在已授权的桌面 Codex 登录下，经隔离 Trendfolio 实例发送两条合成消息。重建实例后按同一 ID 续聊并正确复述代号，历史接口回读两轮消息，桌面 Codex 可读取该会话。

## 会话适配器重构

本轮从既有 Codex 网页会话提取可替换的后端接口，沿用现有 HTTP 契约和本机会话。具体职责见[本地 Agent 适配器](../technical/codex-agent.md)。

- [x] 确定目录职责、统一会话操作和 dsh 历史读取的接入条件。
- [x] 提取 `AgentHarness` 和 `CodexHarness`，在现有工厂装配 Codex。项目对话与验证用临时对话共用适配器目录中的 Codex 文本配置和回合逻辑。
- [x] 现有会话回归通过，覆盖项目范围、当前账号筛选参数、历史分页、同 ID 续聊、流式消息、断开中断及临时对话的独立认证目录。
- [x] `make test` 在允许本机进程检查的环境中通过 460 个用例。`make build` 和 `pnpm --dir frontend api:types:check` 通过，生成的前端接口类型与仓库一致。

现有 `agent-connection.json`、Codex 会话存储及深链接继续使用原格式。发生回归时按同一版本回退 Service 与适配器改动，已有会话和设置可直接供旧版读取。

本轮也使用独立的空 `CODEX_HOME` 初始化真实 App Server 并读取空会话列表。前文的账户发送和桌面互通记录来自此前验收。

dsh 接入以服务端任务和状态订阅验收为前置条件。 [dsh 接入实施计划](dsh-agent.md)

## 第二阶段 标的研究与趋势预测

标的详情以网页为主入口。用户核对材料后手动提交，在网页查看回复和状态，并确认研究归档。已完成的任务提供原生 Codex 会话链接。 [网页标的研究](../guides/agent-workflow.md#网页标的研究)

- [x] 冻结单只 ETF 最近最多 120 个已收盘交易日的前复权行情、指标及交易日历，保留框架、日线策略修订、证据截止和版本。预览列出行情与日历的阻塞缺口，以及 A 股政策、两融等待核实项。发送材料以该标的为限，个人账户、凭据与笔记正文被排除。 [本地研究上下文](../technical/research-context.md)
- [x] 网页预览后手动提交，复用 Agent 执行槽、状态订阅与取消。后端在入队和实际发送前按观察范围、策略与证据时效重新计算资料版本。任务使用有上限的冻结材料和说明。 [项目研究边界](../../AGENTS.md#研究与账户隔离)
- [x] 校验五个交易日的期限、三个情景、支持及反向证据、失效条件、到期复核标准与证据引用。校验通过后保存任务结果，用户确认时由现有笔记服务按原 `context_version` 入库。任务 ID 派生归档请求 ID。
- [x] 合成验收覆盖材料确认、发送、断开重连、结构和引用校验、确认留档及按原版本回读。后端用例覆盖取消、超时、重复提交、行情与日历缺口、入队或发送前失效、无效结果及留档失败后重试。
- [x] 完整链路和回退演练通过后，在启用标的研究的配置下切换默认预测入口，将旧外推保留在「本地趋势外推」。回退时关闭 `agent_target_research_enabled` 并重启，旧外推恢复为默认入口。隔离环境中确认默认日线分类、`make context`、已归档笔记和冻结证据仍可使用。 [现有日线外推](../technical/trend-analysis.md#本地趋势预测)

浏览器验收使用隔离服务、临时 SQLite、合成 OHLCV 与交易日历、合成 Codex 回合。用户确认后只生成一条任务，刷新找回原任务和已归档笔记。另在已授权的本机环境中完成一次真实 Codex 提交、按原冻结版本留档和笔记回读。迁移 `0010` 保存任务校验结果。随附配置默认关闭标的研究，旧外推继续提供回退路径。
