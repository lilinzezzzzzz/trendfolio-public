# 本地 Agent 适配器

网页通过 FastAPI 读写本机 Codex 项目会话。实施顺序和验收记录见[接入计划](../plans/codex-agent.md#会话适配器重构)。

## 职责与接口

`AgentService` 持有后端绑定的项目目录，管理本地 Agent 设置与发送并发，返回会话和消息结果。[应用工厂](../../backend/app/application.py)注入具体适配器，Router 负责组织 HTTP 响应。浏览器使用现有列表、历史和发送接口。 [Service 实现](../../backend/app/services/agent.py)

`app/infrastructure/agents/` 承载本机运行时的适配。`AgentHarness` 定义既有会话操作，以及任务执行所需的账号范围、会话准备和回合结算复核。 [适配器接口](../../backend/app/infrastructure/agents/protocol.py)

任务受理与状态订阅见[Agent 任务契约](agent-tasks.md)。既有会话操作如下。

| 操作            | 语义                                                                   |
| --------------- | ---------------------------------------------------------------------- |
| `list_sessions` | 按后端指定的项目目录返回持久会话摘要和分页游标。                       |
| `read_history`  | 校验目标会话的范围后分页返回可见消息，首屏同时提供可用的最近回合状态。 |
| `send`          | 在指定项目中新建会话或续聊，可逐条发布消息和文本增量，返回本轮结果。   |

输入的项目目录由 Service 给定。适配器在读取正文或恢复会话前核对目标归属。原生会话 ID 和分页游标在适配器接口上是字符串，已有 Codex HTTP 契约继续使用 UUID。前端按消息 ID 用完整消息替换先前收到的增量。请求取消时，适配器将中断传给正在运行的回合。

## Codex 实现

`CodexHarness` 封装 `openai-codex`、App Server 请求和运行时配置。列表在 Codex 侧按项目目录和当前账号筛选，返回后再核对目录与持久会话属性。历史从最近的分页向前翻，页内按消息时间顺序返回。普通发送和流式发送共用会话启动与续聊逻辑，并使用受限文本配置。 [Codex 实现](../../backend/app/infrastructure/agents/codex.py)

项目对话使用本机 Codex 会话和原生 ID，桌面深链接可打开同一会话。`ChatService` 管理验证用临时对话的独立 `CODEX_HOME` 和进程生命周期，与项目对话共用 Codex 的文本配置和回合中断逻辑。现有接口与设置位置见[当前架构](architecture.md#api边界)和[网页操作说明](../guides/agent-workflow.md#codex-对话)。

## 后续接入 dsh

dsh 官方 ACP 的 `session/resume` 恢复模型上下文，网页历史需要另外取得可呈现的消息。接入前需验证同一工作目录内的持久会话能分页回读、按原 ID 续聊，并在网页中止请求时结束当前回合。以历史来源是否支持这些语义决定适配方案。 [dsh 官方 ACP 契约](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/acp/acp/README.md)
