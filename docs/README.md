# 文档索引

按当前任务选择入口。安装、启动和服务管理见[项目 README](../README.md)，目录分工及编写约定见[文档协作约定](AGENTS.md)。

| 当前任务                           | 从这里开始                                                                                                      |
| ---------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| 做一次 ETF 研究                    | [研究策略入口](../strategies/README.md)按问题选择量价复盘、趋势预测或到期验证。                                 |
| 准备行情、运行 CLI 或回查研究笔记  | [Agent 工作流](guides/agent-workflow.md)说明观察列表、命令和归档步骤。                                          |
| 配置行情源、定位数据或检查依据版本 | [配置约定](technical/configuration.md)和[本地数据复用](technical/research-context.md)说明来源、缓存和冻结文件。 |
| 核对 ETF 盘中快照时效              | [独立快照验证](guides/snapshot-validation.md)说明手动采样、离线复算和判读。                                     |
| 了解产品定位或后续开发范围         | 查阅[项目需求](requirements/project.md)、[竞品对比](competitors.md)及[迭代路线](plans/roadmap.md)。             |

## 需求

| 文档                                            | 内容                                       |
| ----------------------------------------------- | ------------------------------------------ |
| [项目需求](requirements/project.md)             | 当前定位、界面范围、手动研究与数据保留边界 |
| [趋势研究规则](requirements/trend-research.md)  | 默认趋势分类、数据门槛和策略验证要求       |
| [多策略中心](requirements/research-strategy.md) | 数据库策略目录、自定义 Markdown 与研究选用 |

## 技术文档

| 文档                                              | 内容与状态                                |
| ------------------------------------------------- | ----------------------------------------- |
| [当前架构](technical/architecture.md)             | 单服务运行、目录职责、存储与接口边界      |
| [Service 层](technical/service-layer.md)          | 当前业务工厂、依赖、事务和归档边界        |
| [本地 Agent 适配器](technical/codex-agent.md)     | 网页会话接口、Codex 适配与运行边界        |
| [Agent 任务与状态订阅](technical/agent-tasks.md)  | 任务执行、取消、重连订阅与恢复            |
| [DeepSeek Harness 接入](technical/dsh-agent.md)   | dsh 原生会话、回合事件与任务订阅边界      |
| [配置约定](technical/configuration.md)            | 当前完整 TOML、行情源、规则及私有数据路径 |
| [数据库契约](technical/database.md)               | 运行约束、数据模型、维护锁和 UUID 迁移    |
| [数据与会计口径](technical/data-contract.md)      | 行情/日历输入、精度、历史账本和来源保护   |
| [日线指标与趋势预测](technical/trend-analysis.md) | 日线指标、质量闸门、趋势外推和历史误差    |
| [网页研究策略](technical/research-strategy.md)    | 策略目录、数据库版本与 Markdown 研究流程  |
| [本地数据复用](technical/research-context.md)     | 资料检查、版本冻结、证据和本地读取        |

## 操作指南

| 文档                                                                   | 使用场景                                   |
| ---------------------------------------------------------------------- | ------------------------------------------ |
| [Agent 工作流](guides/agent-workflow.md)                               | 准备研究资料、执行时段量价分析、复盘与留档 |
| [趋势研究 HTML 报告](../strategies/trend-forecast/templates/output.md) | 生成和归档预测、阶段复核与到期验证报告     |
| [数据库维护与迁移](guides/database-maintenance.md)                     | 备份、升级、恢复及在临时库生成和验证迁移   |

## 实施计划

| 文档                                          | 内容                                   |
| --------------------------------------------- | -------------------------------------- |
| [迭代路线](plans/roadmap.md)                  | 当前优先级、未实现能力和暂不排期范围   |
| [多策略实施计划](plans/research-strategy.md)  | 数据库存储、目录、研究集成和历史验证   |
| [本地 Codex Agent 接入](plans/codex-agent.md) | 项目会话验收、适配器重构及研究入口计划 |
| [Agent 任务与状态订阅](plans/agent-tasks.md)  | 执行、订阅、网页切换和回退的验收计划   |
| [DeepSeek Harness 接入](plans/dsh-agent.md)   | 任务前置验收、dsh 接入和回退顺序       |

实际账户、行情证据、研究报告和密钥继续保存在 Git 忽略的 `private/` 或 `.data/`，不迁入共享文档目录。
