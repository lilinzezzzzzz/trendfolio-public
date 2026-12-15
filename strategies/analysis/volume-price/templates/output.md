# 共用输出模板

默认交付按[时段与请求](../README.md#三时段拆分)选择。信号使用[三种信号与风险提示模板](signals.md)，在对话中给出，按需保存为研究笔记。离线 HTML 用于客观指标和图表，渲染器不会自动生成 Agent 信号。

## 研究笔记与证据

按[量价策略本地留档](../../../../docs/guides/agent-workflow.md#量价策略本地留档)使用 `note`。当前判断记 `analysis`，历史复盘记 `review`。记录当时上下文、规则版本、标的、时段、截止、证据模式，引用[主文件及实际采用的附件](../market-data.md#回执与附件)。复用证据撰写新结论时使用新笔记标识，保留原判断。

信号另记多日位置与分级依据、原关键位、首次观察与候选时间、增强及解除、级别变更、[机会结束或撤销](../intraday-signals.md#候选何时结束)的时间与依据及偏离理由。低吸按[三项记录](../intraday-signals.md#低吸窗口与波段企稳)分别保存窗口结局、企稳依据与修复进度，保留初始支撑、各自失效条件、后续变化时间和未解除风险。窗口结束后仍需在后续笔记中承接未完的波段判断。

## 生成 HTML 报告

生成脚本依赖预先构建好的前端报告产物 `frontend/dist-report/`（执行 `make build` 或 `pnpm --dir frontend build:report` 自动生成）。将本次指标数据保存为 JSON，从项目根目录执行：

```bash
node strategies/analysis/volume-price/templates/render-report.mjs "$report_data" "$report_dir/report.html"
```

默认模式下，脚本通过相对路径外链共享的 `frontend/dist-report/`（CSS + IIFE JS），单份 `report.html` 仅保留本次报告 JSON，在本地使用 Chrome / Edge 打开即可离线渲染。常规日终在 `close/` 保留一份复盘，多次复盘直接原地更新已有 `report.html`（含修正展示、补充口径或补采份额与两融后刷新）；扩展日终按回执目录保存。盘中与午间报告不覆盖已存在的归档报告。若偶发需要拷走单文件分享，可附加 `--inline` 参数将前端产物内联进 HTML。按[本地留档流程](../../../../docs/guides/agent-workflow.md#量价策略本地留档)核对报告链接指向实际使用的冻结证据，并将依据版本写入研究笔记。

| 字段                                                   | 填写内容                                                                                                                                                                                                                                                                                                                            |
| ------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `symbol`、`name`、`session`                            | 标的代码、名称及 `intraday`、`midday` 或 `close`                                                                                                                                                                                                                                                                                    |
| `tradeDate`、`window`、`cutoff`、`generatedAt`         | 北京时间交易日、观察范围、证据截止与报告生成时间                                                                                                                                                                                                                                                                                    |
| `strategy`、`contextVersion`、`evidenceMode`、`status` | 采用的策略名称、冻结上下文版本、证据模式及资料状态                                                                                                                                                                                                                                                                                  |
| `summary`、`highlights`、`metrics`                     | `summary` 与 `highlights`（均可选）填简短客观状态摘要；`metrics`（至多 3 张）为 `{label, value, detail, tone?}` 核心数据卡                                                                                                                                                                                                          |
| `recentWindows`                                        | 盘中／午间可选，结构同冻结证据 `recent_windows`（含 `5m`/`15m`/`30m`/`60m` 及补充买卖盘、资金与分价筹码）。省略时由 `render-report.mjs` 自动从同目录 `evidence.json` 与 `supplemental-evidence.json` 补齐                                                                                                                           |
| `sessionBreakdown`                                     | 盘后可选，结构同冻结证据 `session_breakdown`（全天、上午、午后分段及补充买卖盘、资金与分价筹码）。省略时由 `render-report.mjs` 自动从同目录冻结证据补齐，并附 `daily_close`：15:00 收盘价、同交易日报价快照的昨收及日涨跌（快照日期不符时昨收留空、显示待核实）。报告表格显示实际覆盖时间（如 09:30–11:30）、各段涨跌基准与收价位置 |
| `chart`                                                | `{series, priceUnits, points, description, caption}`，由项目 `Chart`（ECharts）渲染交互折线图。按[同窗走势图](#同窗走势图)填写                                                                                                                                                                                                      |
| `leverage`                                             | 盘后日终两融对象，以「融资」「融券」为键，每项为 `{judgment, evidence, tone?}`                                                                                                                                                                                                                                                      |
| `gaps`、`sources`                                      | `gaps` 为数据缺口／口径提示文本列表；`sources` 为 `{label, url}` 公开来源列表（仅允许 `https://` 链接）                                                                                                                                                                                                                             |

### 重点色标

核心指标卡、标签与两融状态可按以下语义填写 `tone`（A 股红涨绿跌）：

| `tone`    | 颜色   | 适用场景                           |
| --------- | ------ | ---------------------------------- |
| `up`      | 红色   | 上涨、净流入、买盘占优或融资净买入 |
| `down`    | 绿色   | 下跌、净流出、卖盘占优或融资净偿还 |
| `key`     | 蓝色   | 关键状态、放量或震荡横盘           |
| `caution` | 琥珀色 | 缩量提示、待核实或重要数据缺口     |
| 省略      | 中性   | 仅展示客观数值或混合方向           |

### 同窗走势图

午后盘中与盘后报告默认从当天开盘绘至截止分钟。ETF 和对照序列分别以各自首个完整分钟开盘价为涨跌幅基准，横轴按交易分钟计数，午后开盘处标注分隔线。

- 当同目录 `evidence.json` 已有完整双线对齐分钟且省略 `chart` 时，`render-report.mjs` 会自动填充 `chart`；
- 指数有缺口且标的禁用同指数 ETF 备选（如 [588170](../instruments/588170.md)）时，自动降级为标的 ETF 单线图并将缺口记入 `gaps`；
- `series` 为 1 至 2 个名称，`priceUnits` 对应「元」或「点」，`points` 每项为 `{minute, time, prices, returns}`。

交付前可在浏览器中打开生成的 `report.html`，确认离线交互图表、核心指标卡、滚动／分段指标表、日终两融与数据缺口提示均与冻结证据一致。
