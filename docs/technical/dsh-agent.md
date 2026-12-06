# DeepSeek Harness 接入设计

本方案待实施。目标是在 Trendfolio 网页切换 Codex 和 dsh，两者提供同一套项目会话操作。先实现并验收 Codex 的服务端任务管理和状态订阅，再接入 dsh。 [现有 Agent 适配器](codex-agent.md) · [Agent 任务与状态订阅设计](agent-tasks.md) · [dsh 实施计划](../plans/dsh-agent.md)

## 接入边界

以本机 dsh Host 的原生 Session Controller 和 Typert Gateway 为首选验证路径。后端的 `DshHarness` 在同一受控 Host 上通过 HTTP Remote 读写会话，通过 `/api/remote.mux` WebSocket 接收会话事件，再映射到 `AgentHarness` 和任务执行器。浏览器通过现有会话接口读取列表与历史，通过任务接口提交、订阅和取消。Host 的具体发布版本、兼容客户端和运行环境在接入阶段锁定。 [AgentHarness](../../backend/app/infrastructure/agents/protocol.py) · [Session Controller](https://github.com/deepseek-ai/deepseek-harness/tree/master/packages/api/session-controller) · [Typert Gateway](https://github.com/deepseek-ai/deepseek-harness/tree/master/packages/api/gateway)

```text
网页 ── 列表、历史 ────→ AgentService ────────→ DshHarness ──→ 本机 dsh Host
网页 ── 提交、取消 ────→ 任务 Service → 执行器 ─────┘           │
网页 ←── JSONL 状态与预览 ── 订阅接口 ←── 状态提交和预览更新 ←── 回合信号
```

项目目录由后端绑定。首版验证使用独立 `DSH_HOME` 和本机工作目录。任务和会话按 Agent 类型、项目、Host 及已确认的账号或配置范围路由。列表筛选发生在向网页返回数据之前，读取和发送前重新核对目标会话。Host 或账号归属不明时拒绝访问，原范围失效时结束对应订阅并清除预览。连接由后端使用 dsh 支持的认证方式建立，浏览器只连接 Trendfolio。接入使用受限文本配置，并验证命令执行、网页搜索和 MCP 的权限边界。 [本机任务范围](agent-tasks.md#任务身份和执行边界) · [Host 访问控制](https://github.com/deepseek-ai/deepseek-harness/tree/master/packages/api/remote-access)

## 网页能力与 Agent 切换

Codex 和 dsh 共用同一套网页验收标准。用户按项目列出原生会话并分页回读历史，手动新建或按原生 ID 续聊，收到正文预览和任务状态，断开后恢复订阅，并通过停止操作查看已确认的结果。

- **列表和新建。** 用户切换 Agent 后，列表加载所选 Agent 的项目会话，新提交的对话由所选 Agent 创建。网页提交时明确指定所选 Agent，后端核验并固定归属。切换与提交并发时，后端以请求中核验通过的范围为准。
- **已有会话。** 每条会话固定归属于其原生 Agent 和配置范围，历史与续聊始终按该范围和原生会话 ID 查找。不同范围即使返回相同原生 ID，也各自维护会话、缓存和分页游标。
- **已提交任务。** 执行、状态和取消始终使用受理时绑定的 Agent。切换页面时关闭原范围的订阅并清除预览，切回时按任务 ID 和游标恢复进度。停用 Agent 或配置失效时，按原绑定范围校验并处理在途任务。同项目的执行槽由两个 Agent 共享，任务进入 `interrupted` 后仍可能占用执行槽。 [项目执行槽](agent-tasks.md#项目执行槽) · [任务状态与订阅契约](agent-tasks.md#持久化与订阅契约)
- **兼容发送与桌面入口。** 旧 `POST /agent/messages` 和 `POST /agent/messages/stream` 固定调用 Codex，并检查 Codex 的启用状态和共享执行槽。dsh 发送走任务接口。`codex://` 深链接只用于 Codex 会话。dsh 会话只有在验证自身可用的深链接后才显示外部打开入口。

## 原生会话契约

下表核对的是上游主分支代码和契约，核对日期为 2026-12-03。待验证项需要在锁定的发布版本上实测。

| 能力             | 已由上游源码确认                                                                                                                                                                                                                                                                                                                                                                                                                                     | Trendfolio 对接与待验证项                                                                                                                                                                    |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `list_sessions`  | Host `session/list` 读取可见会话摘要，包括 ID、更新时间及可选目录和投影。当前处理器一次返回可见列表，未消费请求类型上的 `cursor`。 [列表实现](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/api/session-controller/src/index.ts#L234-L244) · [摘要类型](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/api/session-controller/src/types.ts#L132-L146)                                                   | 按规范化目录筛选普通会话后再分页，游标绑定当前范围，使用更新时间和原生 ID 确定顺序。验证标题投影、时间单位、相邻目录隔离、大列表开销和列表变动时的分页行为。                                 |
| `read_history`   | Host `session/events` 支持按消息边界向前翻页，使用 `throughSeq` 固定读取上界，`beforeSeq` 指向更早的历史。历史读取可以检查冷会话而不激活 Agent。上游将 `session/page` 标为兼容入口。 [历史接口](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/api/session-controller/src/index.ts#L463-L483) · [分页请求](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/api/session-controller/src/types.ts#L429-L441) | 将原生日志投影为网页可见文本，沿用首屏从末尾读取、页内正序的语义。验证冷读、执行中读、跨页、短页和旧格式历史的处理。最近回合状态无法确认时留空。                                             |
| 新建与同 ID 续聊 | `session/create` 返回实际采用的 `sessionId`。`session/prompt` 按请求中的 ID 解析或恢复目标 Agent，并以 `requestId` 关联输入受理。 [新建与提示词契约](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/api/session-controller/src/types.ts#L239-L305) · [执行实现](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/api/session-controller/src/commands.ts#L323-L397)                                         | 新会话先提交原生 ID 绑定，再发送正文。续聊使用原 ID，已知 ID 缺失、越界或写入冲突时返回相应失败。验证 Host 重启后的恢复、同目录原生会话的续聊及失败时无意外新建。                            |
| 执行与取消       | `session/prompt` 的受理回执描述输入入队。`session/cancel` 请求中断当前活跃回合，并保留待处理输入。`session/updateQueue` 有移除指定队列项的分支。 [取消与队列实现](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/api/session-controller/src/commands.ts#L474-L545)                                                                                                                                                             | 按当前任务核对输入是否入队、是否已被领取、活跃回合归属及最终结果。输入已入队但尚未运行时，只有能精确识别该任务项并确认撤回，才结算为取消。确认不了终态时标记中断，避免误停其他客户端的回合。 |
| 实时事件         | `session/follow` 提供开场快照、有序的持久事件和可选临时正文帧。核心日志记录 `turn/start`、`assistant/message` 和含结束原因的 `turn/end`。 [会话流契约](https://github.com/deepseek-ai/deepseek-harness/tree/master/packages/api/session-controller#use-this-package) · [会话事件类型](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/core/session/src/types.ts)                                                                | 用同一 Host 的流关联本次输入和原生回合，验证请求标识、会话 ID、回合和事件边界。临时正文只更新预览，终态以明确归属的回合结果为准。                                                            |

适配器保留原生会话 ID 字符串和上游游标。现有网页及任务接口以 UUID 为边界，上线前需确认拟接入的 dsh 原生 ID 能通过该边界。存在必需的非 UUID 会话时，先确定有范围的稳定映射或兼容 API 方案，并用冲突样本验收。 [现有会话 Schema](../../backend/app/schemas/agent.py) · [任务身份约定](agent-tasks.md#任务身份和执行边界)

官方 `dsh --profile acp` 可作为执行契约的对照。它支持按目录分页列出、恢复、发送和取消。当前 `session/list` 实现只返回会话 ID 和目录，`session/resume` 只恢复上下文，`session/load` 缺席。网页原生历史回读因此仍需 Host 路径或另行通过验收的历史读取能力。 [dsh 官方 ACP 契约](https://github.com/deepseek-ai/deepseek-harness/tree/master/packages/acp/acp) · [ACP 列表实现](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/acp/acp/src/index.ts#L282-L312)

## 任务执行与状态订阅

现有 `AgentHarness.send()` 在返回本轮答复时带回会话 ID，通过调用取消中断回合。任务管理基础阶段需先验收发送前提交会话绑定与显式取消的公共契约。`DshHarness` 接入时复用该契约。持久任务状态、取消请求及 SQLite 提交由任务 Service 管理，dsh 调用在任务事务外执行。 [当前适配器接口](../../backend/app/infrastructure/agents/protocol.py) · [任务执行边界](agent-tasks.md#任务身份和执行边界)

1. 执行器领取任务后复核范围和执行互斥。新建时先提交 Host 返回的原生 ID。续聊时先确认目标和当前活动状态。发送前建立被动 `follow` 并取得基线，按 `queue` 模式提交。上游 `requestId` 在提交前固定并可从持久任务记录还原，用于关联原生输入和回合。收到受理回执后等待该回合的执行结果。 [Host 请求标识映射](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/api/session-controller/src/index.ts#L405-L435)
2. 适配器用原生事件向执行器提供可见消息和文本增量。预览保留在有界内存，允许合并并使用独立版本号。任务的 `seq` 由服务端状态事务产生，dsh 日志序号只用于上游定位、补读和去重。订阅仍按 `after_seq` 补发任务状态，浏览器断开只释放订阅资源。
3. 本任务回合的 `turn/end` 确认正常完成且留有有效答复时提交 `succeeded`。明确失败或正常结束但无有效答复时提交 `failed`。确认输入已撤回，或已关联回合记录了与请求相符的取消原因时，提交 `cancelled`。取消和正常完成竞争时保留已确认的实际结果。当前进程遇到上游事件缺口可按原生序号补读。仍无法核对终态时提交 `interrupted`，保留已知原生 ID 并提示回读历史。 [原生回合终态](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/core/session/src/types.ts#L194-L236)
4. 终态和状态事件在同一短事务提交，订阅交付终态后关闭。网页刷新原生历史，用正式消息替换累积预览。运行实例启动后恢复遗留任务的状态，新的执行由用户手动提交触发。 [任务状态与订阅契约](agent-tasks.md#持久化与订阅契约)

dsh 持有会话正文和续聊上下文。Trendfolio 沿用任务元数据及轻量状态事件，正文预览限本进程。启用前需验证同一原生会话存在其他活动客户端时的占用判断和取消归属。

如果 Trendfolio 断连或重启时 dsh Host 仍在运行，执行器按持久占用记录回查原 Host 和会话，以本任务的上游请求标识确认输入是否待处理、回合是否仍活动。即使界面已显示 `interrupted`，同一项目的其他 dsh 会话、Codex 和兼容发送仍等待原占用结清。重新连通 Host 和收到取消回执只能触发复核。释放执行槽需要确认原任务已撤回或已结束，且没有属于它的待处理输入。发布版无法证明这些条件时，dsh 保持关闭。 [项目执行槽](agent-tasks.md#项目执行槽)
