# ETF 量价策略

按次研究观察列表里的沪深上市、跟踪境内股票的权益 ETF。盘中看盘以[三种信号](intraday-signals.md#三种信号)为主，午间和盘后默认只看已发生的量价事实。只使用连续竞价且目标窗口成交可核实的标的。跨境、债券、货币等 ETF 需另核交易时段和比较口径。

**[低频波段](intraday-signals.md#整体策略架构)以[低吸](intraday-signals.md#低吸)和[高抛](intraday-signals.md#高抛)为主，[追涨](intraday-signals.md#追涨)为补充。** 允许卖飞。三种信号都结合多日背景、本轮结构和盘中变化。多日重要位置出现下跌衰竭、缩量复测有承接且买盘推高收价时，[核心低吸](intraday-signals.md#低吸位置与分级)可先于趋势修复。强跌风险仍在时等待修复，破位及时提示[风险](intraday-signals.md#风险与关键位)。

机会窗口与波段判断分开记录。窗口结束后，[低吸](intraday-signals.md#低吸窗口与波段企稳)继续跟踪企稳依据与修复进度，[追涨](intraday-signals.md#追涨窗口与波段突破)继续跟踪突破状态与延续进度，[高抛](intraday-signals.md#高抛窗口与波段见顶迹象)继续跟踪见顶迹象与转弱进度。

## 三时段拆分

先按用户明确要求选择输出，再按北京时间确定观察窗口。请求的是历史日期时，以目标时点为准。

| 请求示例                                   | 采集参数                                                                | 默认交付                                                              |
| ------------------------------------------ | ----------------------------------------------------------------------- | --------------------------------------------------------------------- |
| 看一下 588170 盘中走势                     | `--slot intraday --intraday-metrics --supplemental`                     | [波段简报](templates/intraday-signals.md)，简列三种信号、风险与关键位 |
| 回看某日 10:35 的信号                      | 上述命令加 `--cutoff 10:35`                                             | [截至该分钟的回放](replay.md)，不使用其后行情                         |
| 只看基础量价、资金流或盘口                 | `--slot intraday --supplemental`                                        | 按[盘中指标口径](market-data.md#盘中指标查询)回答所问字段，不附信号   |
| 只看趋势分段、推动能力、多日同窗或历史分价 | `--slot intraday --intraday-metrics`                                    | [扩展指标](signal-evidence.md#从回执定位证据)中的所问字段，不附信号   |
| 午间复盘、看上午截至 11:30 的行情          | `--slot midday --supplemental`                                          | [午间指标](templates/midday.md)                                       |
| 收盘复盘、复盘某日全天                     | `--slot close --supplemental`                                           | [日终指标](templates/close.md)，含上下午分段、份额与两融              |
| 午间或盘后要求回放信号                     | 另用 `--slot intraday --cutoff HH:MM --intraday-metrics --supplemental` | [按指定时点回放](replay.md)，与午间、日终事实分列                     |

只说「复盘某只 ETF」时，连续竞价时看最新完整分钟，收盘集合竞价期间沿用最后一个已完成的连续竞价分钟并注明截止，午休看午间，收盘后看日终。非交易日或盘前回看最近已完成交易日，写明实际日期。明确要求盘中信号但尚无可用分钟时说明缺口，不把上一交易日的信号当作当前信号。未来走势、盘前预测及预测验证使用[趋势预测策略](../trend-forecast/README.md)。

## 执行顺序

1. **选证据。** 按[标的与板块资料](#标的与板块资料)核对代码、指数和份额变更。按[上下文版本](market-data.md#上下文版本选择)绑定观察日，看盘先[核对上一有效记录](intraday-signals.md#跨交易日跟踪)，有已确认的波段时带上起点和确认时间，再按时段[采集](market-data.md#手动采集一个时段)。新研究可以从空归档开始，按交易日历取证，不依赖历史示例或旧 `private/` 路径。
2. **分开核验。** 核对主证据、指标附件和补充附件的绑定与指纹。按[资料闸门](market-data.md#资料闸门)逐项降级。直接读取[采集器已提供的指标](signal-evidence.md#从回执定位证据)，无需手动复算。Agent 结合证据判断信号。
3. **判断。** 按[四个判断维度](intraday-signals.md#四个判断维度)核对事件前的波段和本次变化。先提示重要风险，再复核[已有候选](intraday-signals.md#候选何时结束)和新信号。盘中更新须[逐分钟复核间隔内的高抛](intraday-signals.md#每次更新复核高抛)，包括已经结束的机会。[换手率](market-data.md#换手率的份额基准)逐项优先用 `as_of`，严格回放只用 `as_of`。分歧时查[量化参考](signal-evidence.md)。纯指标见[盘中](market-data.md#盘中指标查询)或[盘后](post-close.md)，术语见[术语表](glossary.md)。
4. **交付。** 按上表输出。信号附关键价位、反证和失效条件，不给仓位或交易指令。低吸成立后有依据时附[风险收益比](signal-evidence.md#风险距离与收益风险比)。离线报告或笔记按[输出与留档](templates/output.md)办理。

## 模板选择

盘中看盘和单点回放使用[波段简报](templates/intraday-signals.md)。只查指标时按[盘中指标口径](market-data.md#盘中指标查询)回答所问字段，不附信号。午间和日终分别使用[午间模板](templates/midday.md)和[日终模板](templates/close.md)。按需生成[离线图表](templates/output.md#生成-html-报告)。[回放样例](examples.md)仅供核对计算和状态变化。

## 标的与板块资料

先查[标的目录](instruments/README.md)的指数映射和份额变更，再查[板块目录](sectors/README.md)的指数来源与备选策略。以下标的仅对照各自的跟踪指数，指数资料不足时标明缺口，不换用同指数 ETF。

- [515880 通信ETF国泰](instruments/515880.md) 对照 [931160 中证全指通信设备指数](sectors/931160.md)。
- [588170 科创半导体ETF华夏](instruments/588170.md) 对照 [950125 上证科创板半导体材料设备主题指数](sectors/950125.md)。
