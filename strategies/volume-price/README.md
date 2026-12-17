# ETF 量价策略

## 适用范围

按次研究观察列表里的沪深上市、跟踪境内股票的权益 ETF。盘中看盘以[三种信号](signals.md#三种信号)为主，午间和盘后默认只看已发生的量价事实。只使用连续竞价且目标窗口成交可核实的标的。跨境、债券、货币等 ETF 需另核交易时段和比较口径。

低频波段以低吸、高抛为主，追涨为补充。先提示重要风险，再按[信号规则](signals.md)判断。机会窗口和波段状态[分别记录](signal-lifecycle.md#统一信号分级)，窗口结束后继续跟踪未完的波段。

## 三时段拆分

先按用户明确要求选择输出，再按北京时间确定观察窗口。请求的是历史日期时，以目标时点为准。

| 请求示例                                   | 采集参数                                                                | 默认交付                                                                |
| ------------------------------------------ | ----------------------------------------------------------------------- | ----------------------------------------------------------------------- |
| 看一下 588170 盘中走势                     | `--slot intraday --intraday-metrics --supplemental`                     | [波段简报](templates/intraday.md)，简列三种信号、风险与关键位           |
| 回看某日 10:35 的信号                      | 上述命令加 `--cutoff 10:35`                                             | [截至该分钟的回放](replay.md)，不使用其后行情                           |
| 只看基础量价、资金流或盘口                 | `--slot intraday --supplemental`                                        | 按[盘中指标口径](data/indicators.md#盘中指标查询)回答所问字段，不附信号 |
| 只看趋势分段、推动能力、多日同窗或历史分价 | `--slot intraday --intraday-metrics`                                    | [扩展指标](signal-evidence.md#从回执定位证据)中的所问字段，不附信号     |
| 午间复盘、看上午截至 11:30 的行情          | `--slot midday --supplemental`                                          | [午间指标](templates/midday.md)                                         |
| 收盘复盘、复盘某日全天                     | `--slot close --supplemental`                                           | [日终指标](templates/close.md)，含上下午分段、份额与两融                |
| 午间或盘后要求回放信号                     | 另用 `--slot intraday --cutoff HH:MM --intraday-metrics --supplemental` | [按指定时点回放](replay.md)，与午间、日终事实分列                       |

只说「复盘某只 ETF」时，连续竞价时看最新完整分钟，收盘集合竞价期间沿用最后一个已完成的连续竞价分钟并注明截止，午休看午间，收盘后看日终。非交易日或盘前回看最近已完成交易日，写明实际日期。明确要求盘中信号但尚无可用分钟时说明缺口，不把上一交易日的信号当作当前信号。未来走势、盘前预测及预测验证使用[趋势预测策略](../trend-forecast/README.md)。

## 执行顺序

1. **选证据。** 按[标的资料](instruments/README.md)核对跟踪指数及份额变更。绑定[上下文版本](data/collection.md#上下文版本选择)，盘中更新先[核对上一有效记录](signal-lifecycle.md#跨交易日跟踪)，已确认波段带上起点和确认时间。新研究可从空归档开始，按[采集说明](data/collection.md#手动采集一个时段)取证。
2. **核验。** 分别核对[主证据和附件](data/collection.md#回执与附件)的绑定、指纹和截止。按[资料闸门](data/evidence.md#资料闸门)逐项处理缺口，直接读取已提供的指标。
3. **判断。** 纯指标请求按上表交付。信号请求用[四个维度](signals.md#四个判断维度)复核事件前的波段和本次变化。逐分钟检查[间隔内的高抛](signals.md#每次更新复核高抛)，包括已结束的机会。[换手率](data/indicators.md#换手率的份额基准)逐项优先用 `as_of`，严格回放只用 `as_of`。
4. **交付。** 信号附关键价位、反证和失效条件，不给仓位或交易指令。低吸成立后有依据时附[风险收益比](signal-evidence.md#风险距离与收益风险比)。报告和笔记按[输出与留档](templates/output.md)办理。

## 按需查阅

- **资料与指标**　[标的目录](instruments/README.md) · [指数目录](indices/README.md) · [指标口径](data/indicators.md#盘中指标查询) · [术语表](glossary.md)
- **信号与验证**　[量化证据](signal-evidence.md) · [信号生命周期](signal-lifecycle.md#统一信号分级) · [回放与验证](replay.md)
- **教学案例**　[简报排版](examples/intraday-report.md) · [历史复核](examples/signal-review.md) · [计算示例](examples/calculations.md) · [指数对齐](examples/data-validation.md)
