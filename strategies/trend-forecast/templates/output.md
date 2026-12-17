# 趋势研究 HTML 报告

先按[预测正文](forecast.md)或[验证正文](review.md)整理研究内容，再填写 JSON。[生成脚本](../../../frontend/scripts/reports/trend-forecast/render-report.mjs)将[页面模板](../../../frontend/src/features/trend-forecast-report/report.html)、样式和脚本内联成单个离线文件，无需构建量价报告。

## 生成与留档

按本次笔记的 `request_id` 新建 `private/trend-forecast/<标的代码>/<request_id>/`。在项目根目录运行下方命令，`report_data` 为本次 JSON 的路径，`report_dir` 为已建立的报告目录。生成脚本只创建新文件。

```bash
node frontend/scripts/reports/trend-forecast/render-report.mjs "$report_data" "$report_dir/report.html"
```

在浏览器打开报告，核对期限、情景或复核判定、证据版本及资料来源。通过 `note` 留档，正文写入报告和证据相对于项目根的路径。预测保存为 `analysis`，验证保存为 `review`，可定位原记录时引用原预测。对话中给出结论和 HTML 链接。[笔记留档](../../../docs/guides/agent-workflow.md#研究笔记与待执行计划)

## 共用字段

| 字段                               | 填写内容                                                                                               |
| ---------------------------------- | ------------------------------------------------------------------------------------------------------ |
| `kind`                             | `forecast` 为预测，`review` 为验证                                                                     |
| `symbol`、`name`、`summary`        | 标的代码、名称和本次核心判断                                                                           |
| `framework`、`contextVersion`      | 本次采用的框架及冻结上下文版本                                                                         |
| `cutoff`、`generatedAt`            | 本次证据截止和生成时点，注明日期、时间及时区                                                           |
| `evidencePaths`、`sources`、`gaps` | 可选文字路径列表、公开 HTTPS 来源 `{label, url}` 列表、资料缺口和影响的文字列表                        |
| `model`                            | 可选 `{name, version, window, result}`。分别记录模型名称、实现版本、预测日期与期限、输出或与实际的对照 |

正文与表格使用纯文本。证据路径写相对于项目根的路径，资料的各自可得时间和统计口径按[研究前提](../README.md#研究前提与证据口径)说明。

## 预测字段

`forecast` 填 `window`（起止交易日）、`checkAt`（到期复核时点及时区）、`criterion`（可验证的基准、口径与判断标准）。`drivers` 可填 `{title, body}` 列表，优先列明主导因素、相反证据与政策及两融核对结果。完整研究按[十个维度](../dimensions.md)准备证据。

`forecast.scenarios` 分别填写 `base`、`improved`、`worse`。每项包括 `observation`（预计表现）、`conditions`（支持或触发条件）、`invalidation`（失效条件）、`checkAt`（复核时点与资料）。暂无证据支持的内容写明待核实项及原因。

`forecast.dailyChart` 用于展示冻结证据中的日线走势。默认取截止时最近 30 个已完成交易日，至少需要两个可核实的前复权收盘价。资料不足时省略图表，并在 `gaps` 里写明原因。

- `points` 按交易日升序填写 `{date, close}`。日期用 `YYYY-MM-DD`，收盘价为以元计的前复权数值。应有交易日缺少收盘价时填 `null`，图中断开。
- `levels` 按本次预测使用的同口径关键价位填写 `{label, low, high, tone}`。单一价位省略 `high`，区间同时填写上下限。`tone` 可选 `key`、`up`、`down`、`caution`，默认 `key`。
- `caption` 写明实际覆盖日期、复权口径和冻结证据来源。报告提供可展开的逐日收盘价表。

## 验证字段

`review.stage` 按已核实的期限填写 `interim`（阶段复核）、`expiry`（到期验证）或 `unknown`（期限无法核实）。`review.observedWindow` 填本次实际观察起止。`review.original` 填可核实的 `noteId`、`publishedAt`、`window`、`criterion`、`framework`、`contextVersion`、`cutoff` 和 `evidencePaths`，均沿用原预测记录。

`review.checks` 逐项填 `{item, original, actual, verdict}`，分别记录核对项、原判断和标准、实际事实与证据、判定及原因。找不到原记录时可省略 `review.original`，在核对项中写明无法验证的原因。将当时可得资料、后来披露的资料和中途修订各自标注时间。
