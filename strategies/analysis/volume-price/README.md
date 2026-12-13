# ETF 量价策略

按次研究观察列表里的沪深上市、跟踪境内股票的权益 ETF。盘中看盘以[三种信号](intraday-signals.md#三种信号)为主，午间和盘后默认只看已发生的量价事实。只使用连续竞价且目标窗口成交可核实的标的。跨境、债券、货币等 ETF 需另核交易时段和比较口径。

**[高抛低吸 + 四维度分析](intraday-signals.md#整体策略架构)。** 低频波段交易以高抛、低吸为核心，追涨为补充。**允许卖飞，尽量不接飞刀。** [高抛](intraday-signals.md#高抛)在上攻受阻、买盘枯竭时及时提示，[低吸](intraday-signals.md#低吸)须有承接和价格修复的证据。[风险提示](intraday-signals.md#风险与关键位)贯穿整个波段。三种场景都从[趋势、位置、量能、买卖力量与价格反馈](intraday-signals.md#四个判断维度)综合判断，允许连续多日没有核心候选。

## 三时段拆分

先按用户明确要求选择输出，再按北京时间确定观察窗口。请求的是历史日期时，以目标时点为准。

| 请求示例                                   | 采集参数                                                                | 默认交付                                                            |
| ------------------------------------------ | ----------------------------------------------------------------------- | ------------------------------------------------------------------- |
| 看一下 588170 盘中走势                     | `--slot intraday --intraday-metrics --supplemental`                     | [波段简报](templates/signals.md)，简列三种信号、风险与关键位        |
| 回看某日 10:35 的信号                      | 上述命令加 `--cutoff 10:35`                                             | [截至该分钟的回放](replay.md)，不使用其后行情                       |
| 只看基础量价、资金流或盘口                 | `--slot intraday --supplemental`                                        | [纯指标表](templates/intraday.md)或所问字段，不附信号               |
| 只看趋势分段、推动能力、多日同窗或历史分价 | `--slot intraday --intraday-metrics`                                    | [扩展指标](signal-evidence.md#从回执定位证据)中的所问字段，不附信号 |
| 午间复盘、看上午截至 11:30 的行情          | `--slot midday --supplemental`                                          | [午间指标](templates/midday.md)                                     |
| 收盘复盘、复盘某日全天                     | `--slot close --supplemental`                                           | [日终指标](templates/close.md)，含上下午分段、份额与两融            |
| 午间或盘后要求回放信号                     | 另用 `--slot intraday --cutoff HH:MM --intraday-metrics --supplemental` | [按指定时点回放](replay.md)，与午间、日终事实分列                   |

只说「复盘某只 ETF」时，连续竞价时看最新完整分钟，收盘集合竞价期间沿用最后一个已完成的连续竞价分钟并注明截止，午休看午间，收盘后看日终。非交易日或盘前回看最近已完成交易日，写明实际日期。明确要求盘中信号但尚无可用分钟时说明缺口，不把上一交易日的信号当作当前信号。未来走势、盘前预测及预测验证使用[趋势预测策略](../trend-forecast/README.md)。

## 执行顺序

1. **选证据。** 按[标的与板块资料](#标的与板块资料)核对代码、指数和份额变更。按[上下文版本](market-data.md#上下文版本选择)绑定观察日，看盘先[核对上一有效记录](intraday-signals.md#跨交易日跟踪)，有已确认的波段时带上起点和确认时间，再按时段[采集](market-data.md#手动采集一个时段)。新研究可以从空归档开始，按交易日历取证，不依赖历史示例或旧 `private/` 路径。
2. **分开核验。** 核对主证据、指标附件和补充附件的绑定与指纹。按[资料闸门](market-data.md#资料闸门)逐项降级。直接读取[采集器已提供的指标](signal-evidence.md#从回执定位证据)，无需手动复算。Agent 结合证据判断信号。
3. **判断。** 盘中按[核心策略](intraday-signals.md)先看事件前的[波段背景](signal-evidence.md#波段阶段与切换)，再核对本次价格和成交如何改变原结构。先提示重要风险，再复核[已有候选](intraday-signals.md#候选何时结束)和新信号。[换手率](market-data.md#换手率的份额基准)优先用 `as_of`，某项缺失时可用完整可比的 `retrospective` 参与波段判断并注明估算口径。严格回放只用 `as_of`。遇到分歧或需要明细时，查[跨日换手](signal-evidence.md#跨日分段比较)和[量化参考](signal-evidence.md)。只要数值时查[盘中指标](intraday.md)或[盘后指标](post-close.md)。术语见[术语表](glossary.md)。
4. **交付。** 按上表输出。信号附关键价位、反证和失效条件，不给仓位或交易指令。需要离线报告或笔记时按[输出与留档](templates/output.md)办理。

## 模板选择

[波段简报与偏离记录](templates/signals.md)用于对话与研究笔记。[盘中](templates/intraday.md)、[午间](templates/midday.md)、[日终](templates/close.md)模板用于纯指标与离线图表。阅读[回放样例](examples.md)可核对计算和状态变化，样例不参与当前信号判断。

## 标的与板块资料

先查[标的目录](instruments/README.md)的指数映射和份额变更，再查[板块目录](sectors/README.md)的指数来源与备选策略。[588170](instruments/588170.md)仅对照 [950125](sectors/950125.md)，指数不足时标明缺口，不换用同指数 ETF。
