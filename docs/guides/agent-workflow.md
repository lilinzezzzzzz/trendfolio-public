# Agent 研究工作流

从项目根目录运行研究 CLI，使用独立观察列表和公开资料。网页服务和个人账户都不是运行 CLI 的前提。按请求选择[研究策略](../../strategies/README.md)，再[准备冻结上下文](#agent-如何承接上下文)。量价复盘使用[分钟采集与信号交付流程](#量价策略三时段研究)，未来走势和原预测复核使用[预测与到期验证流程](#趋势预测与到期验证)。

历史研究记录引用旧绝对路径时，如存在 `private/workflow/path-migrations.json`，参照其中的映射替换旧目录前缀，保留后续相对路径。映射用于查找，历史正文和原始证据按原文保存。

## Codex 对话

在 Trendfolio 的「本地设置 → Agent Providers」打开「本机 Codex」开关。设置会立即保存，卡片会检查并显示能否读取项目会话。也可随时点击「检查连接」重查。设置页以只读文本显示当前 Trendfolio 仓库路径。首次使用可在 Codex App 的本地项目里添加此目录。对话和登录由当前 Codex App 管理。

网页「Codex 对话」只列工作目录与绑定路径完全匹配的本地会话，包括同一目录下的独立会话。点击标题可在网页查看消息并继续对话。点击页首的 `+` 进入新建页，发送第一条消息时在本机 Codex 会话库中创建会话。详情页的「在 Codex App 中打开」可进入桌面端的同一条会话。停用 Agent 会关闭项目会话入口。

Codex 尚未命名的会话会用首条消息的简短预览作标题。网页发送后，项目会话会随 Codex 生成进度显示回复，并实时渲染 Markdown。点击「停止」可中断本轮生成并保留输入草稿。页内切换时已发送的请求继续处理。每次打开会话时重新读取已保存的消息，也可手动点击「刷新消息」。若上一轮已中断，页面会显示该状态并保留已保存的消息。

发送前核对输入，续聊时已有会话上下文也会交给 Codex 使用。网页发送使用受限文本模式，关闭命令执行、网页搜索、钩子和配置中的 MCP 服务。要让 Agent 读取策略文件、运行 CLI 或归档报告，可在桌面 App 打开同一项目会话，并使用该会话获准的工具。若桌面正在使用同一会话，等当前操作结束后再发送。

### 临时网页对话

验证用的独立网页对话位于 `/chat/temporary`。它使用 Trendfolio 后端依赖提供的本机 Codex 运行时。同一页面内可以连续追问，并可停止当前生成或新建对话。服务实例只保留一个临时会话，刷新页面或重启后从新对话开始。

首次使用该临时入口时，在项目根目录通过本机 `codex` CLI 登录专用目录。以下命令使用默认 `data_dir`，自定义配置时改用对应数据目录下的 `codex/`。完成登录后，在 `/chat/temporary` 发送消息。

```bash
install -d -m 700 .data/codex
CODEX_HOME="$PWD/.data/codex" codex -c 'cli_auth_credentials_store="file"' login
```

Trendfolio 只提交输入框中的消息，行情证据和研究记录由其他入口管理。请勿在消息中输入凭据或账户信息。回复在页面内以文本呈现。未来趋势预测的迁移见[接入计划](../plans/codex-agent.md)。

## 研究观察列表

研究范围以独立的 `research_targets` 为准。在标的中心的 ETF 观察列表中添加六位代码与名称，或移出标的。移出仅停用标的，不删除行情、持仓或旧报告。升级至 `0003` 时从最近持仓快照（缺少时使用初始基准）建立一次初始列表，之后持仓同步不覆盖用户维护的研究范围。首次初始化持仓仅在从未建立观察列表时提供初始标的。

```bash
sh backend/entrypoints/research.sh targets
sh backend/entrypoints/research.sh target-add <六位证券代码> <名称>
sh backend/entrypoints/research.sh target-remove <六位证券代码>
```

尖括号为说明占位，运行时替换为实际值。添加观察不自动采集行情；随后运行 `sync` 或在标的中心更新行情。

## 日常入口

在 Trendfolio 项目根目录执行以下命令。

```bash
# 更新真实日线与交易日历；不会发送持仓份额或金额。
make research-sync

# 导出行情证据、近期判断、研究笔记与待复核计划索引。
make context

# 在对应时段运行；默认先检查并按需补齐资料，再生成规则报告。
make premarket
make midday
make close
```

程序规则报告的有效窗口由 `research.slots` 控制，当前均按北京时间：盘前 07:00–09:10、午间 11:35–12:50、收盘 15:30–16:30（截止时间不含）。这些窗口只做报告有效性校验，不触发定时执行。非交易日记录 `skipped`；时段不符记录 `outside_window`；数据不全或采集失败记录 `needs_data`。这些状态均不输出可用的当前行动提示。报告保留来源和警告，不以模拟数据兜底。

直接调用 `analyze` 时，`--offline` 只用本地资料，`--request-id` 用于重试同一请求。下面示例在收盘窗口运行，重试时沿用同一标识。另一次独立复核使用新的标识。

```bash
sh backend/entrypoints/research.sh analyze --slot close --offline --request-id research-close-example
```

回看历史交易日的行情走[量价策略](../../strategies/volume-price/README.md)，按目标截止时点选证据。

## Agent 如何承接上下文

完整资料复用、准备与导出契约见 [本地数据复用](../technical/research-context.md)。

1. 当前分析从项目根运行 `make context` 或 `sh backend/entrypoints/research.sh prepare`，按本次返回的 `frozen_path` 读取冻结包，核对包内 `context_version` 与返回值一致。历史复盘优先读取目标时点的冻结包，按[版本选择与历史复盘口径](../../strategies/volume-price/data/collection.md#上下文版本选择)处理缺口。确认规则版本及各标的资料状态。目录可配置，滚动 `current_context.json` 可被其他准备任务更新。本地检查不联网，重复准备复用同一版本。
2. 按 `research_targets` 确认范围，读取 `material_inventory` 的日期、来源、批次和复用状态。需要时用 `prepare --fetch-missing` 补取；区分补取、日历核对、等待和其他核实事项。查看 [同花顺补充证据](../technical/research-context.md#同花顺补充证据)时，分别核对净值日期、交叉验证范围和差异。缺少 `hithink` 记录时不得声称已核验。
3. 冻结包保留精简摘要，完整行情按该包的 `market_evidence_file` 读取。历史来源不会被新批次覆盖。Agent 直接读取本地版本与证据，网页不再提供上下文预览或导出。
4. 阅读 `recent_notes` 索引、`last_ready_report` 行情摘要和 `context_changes`；按需通过 `note_file` 查阅对应研究观点，旧记录按原适用范围与时间核对，不当作当前结论。规则条件来自共享指标口径，不替代 Agent 的解释与核实。
5. 当前上下文和新时段报告不包含 `account` 或已执行账本，也不读取初始私人正文。历史笔记中的个人持仓与资金信息不作为研究输入；账户变化不使研究版本失效。
6. 研究笔记显式填写实际采用的 `context_version`，可直接关联冻结包。历史复盘填写依据日期和目标截止，使用 `review` 类别保存。

检查和组织资料可随时进行。三时段入口仍遵循窗口和质量校验，上下文准备成功不等同于研究信号可用。

## 趋势预测与到期验证

用户询问未来走势或周度展望时，先[准备上下文](#agent-如何承接上下文)，按[ETF 趋势预测策略](../../strategies/trend-forecast/README.md)确定期限和原始证据，用[预测模板](../../strategies/trend-forecast/templates/forecast.md)形成并保存判断。用户要求验证既有预测时，先定位原笔记，再按[验证模板](../../strategies/trend-forecast/templates/review.md)追加到期或阶段复核。两种用途默认按[趋势研究 HTML 流程](../../strategies/trend-forecast/templates/output.md)生成报告并在笔记中记录路径。只要求复盘某只 ETF 时，默认走[量价策略三时段研究](#量价策略三时段研究)。

### 网页标的研究

启用 [Codex 标的研究](../technical/configuration.md#agent-任务)后，在标的详情的「趋势与预测」中选择「准备研究材料」。页面冻结该 ETF 的已收盘前复权日线、指标和交易日历，并标出资料缺口。交易日历必须覆盖最近已收盘日和接下来五个预测交易日。政策、两融等未提供的公开资料会列为待核实。

北京时间 15:00 收盘时，以当日为首个预测日的材料失效。15:15 后核对当日日线并重新准备，预测从下一交易日起算。

核对资料后选择「确认并提交给 Codex」。可离开页面后回到同一标的恢复任务状态，也可在运行时请求取消。回复通过结构和证据引用校验后，页面展示基准、改善、恶化三个情景及到期复核标准。未留档时，选择「返回材料准备」后须确认放弃才会清除回执。

已完成并通过校验的预测可以跨日留档，按原冻结上下文保存为历史研究记录。确认留档会入库，并把本条笔记导出到配置的工作流目录 `notes/<笔记 ID>.json`。笔记引用原证据版本和策略修订。若本地文件缺失或内容与数据库不一致，选择「从数据库重新导出」，确认后会重新生成文件并替换不一致的导出副本。

「本地趋势外推」提供原有的 60 日模型。关闭 Codex 标的研究开关后，标的详情恢复以本地外推为默认入口，已有笔记仍可按原上下文版本复盘。 [本地趋势预测](../technical/trend-analysis.md#本地趋势预测)

## 规则上下文

在网页策略中心创建或复制 Markdown 策略，详情地址的最后一段为策略 ID。需要选用时，从项目根执行 `sh backend/entrypoints/research.sh context --strategy-id <策略ID> --symbol <观察标的代码>`，多个标的重复传入 `--symbol`。输出中的 `frozen_path` 指向该次冻结包，保存研究笔记时传入对应的 `context_version`。省略选择的 `make context` 使用内置日线策略。详见[策略操作](../technical/research-strategy.md)。

## 量价策略三时段研究

Agent 按[三时段拆分](../../strategies/volume-price/README.md#三时段拆分)与[执行顺序](../../strategies/volume-price/README.md#执行顺序)选择交付。盘中默认运行 `volume-price --slot intraday --intraday-metrics --supplemental`，按[盘中策略](../../strategies/volume-price/signals.md)判断低吸、追涨、高抛，另列风险与关键位。明确只看指标时按所问字段交付。午间、盘后默认纯指标，按需另做[信号回放](../../strategies/volume-price/replay.md)。

一次采齐目标时段所需附件。按[回执与附件](../../strategies/volume-price/data/collection.md#回执与附件)分别查验主证据、历史同窗与补充来源。单项缺口不影响其他已核实的结果。按需生成[离线指标报告](../../strategies/volume-price/templates/output.md#生成-html-报告)，信号及偏离依据写入对话或笔记。前述 `make premarket/midday/close` 仍生成各自的规则报告。

如需承接此前的量价解释，通过笔记索引读取同标的的相关记录，区分原记录及本次补充的证据。按[本地留档](#量价策略本地留档)保存本次记录。

### 盘中量价与历史回看

在「标的中心 → 标的详情 → 趋势与预测」展开「盘中量价与历史回看」。选择交易日和北京时间截止分钟，点「获取同窗指标」补取缺失行情。选今天、清空截止分钟可获取最新完整分钟并留存真实报价。展开或切换日期只读本地归档，选「重新采集」才会跳过缓存。收盘后的连续竞价指标仍截至最后一个连续竞价分钟。

在项目根目录也可用以下命令。将尖括号替换为观察列表标的和交易日。历史盘中回看必须指定截止分钟。

```sh
sh backend/entrypoints/research.sh volume-price --symbol <ETF代码> --date <YYYY-MM-DD> --slot intraday --cutoff 14:47 --intraday-metrics
```

- 只需历史同窗成交量时把开关改为 `--historical-volume`。两个开关都不传时沿用原两日采集。读取 `results.historical_volume` 的 `5m`、`15m`、`30m`、`60m`、`since_open`。每窗按份逐日求和，`periods.5d` 和 `periods.20d` 分别给出有效数、缺口、中位数、倍数与分位（并列样本计一半）。短窗不跨午休，累计量扣除竞价。缺日或份额变更不可比时不补位。
- `--intraday-metrics` 另给出 `metrics.motion`、`phases`、`flows` 和 `profiles`。用前一分钟收价或半场首分钟开价计算涨跌基点，分别除以分钟数和成交额（亿元）得到速度与每亿元涨跌。相邻等长窗速度差除以窗长得到加速度。最近三段主动买卖额按通达信聚合分笔标签估算，从截止向前切分互不重叠的 5 分钟窗。买占比为买额占买卖额之和的百分比。
- 每次更新按[高抛复核顺序](../../strategies/volume-price/signals.md#每次更新复核高抛)检查上次截止后是否出现过候选。用 `metrics.trend.path` 和 `metrics.trend.high_retests` 对照[分钟方向与再攻](../../strategies/volume-price/signal-evidence.md#分钟方向与再攻对照)，记录间隔内的窗口结局及实际提示时间。仍由用户手动触发。
- `--intraday-metrics` 还提供 [ETF 份额与换手率](../../strategies/volume-price/data/indicators.md#换手率的份额基准)。读取 `metrics.turnover.as_of.windows.since_open.current.turnover_pct` 和同窗 `periods.5d`、`periods.20d`。仅有 `retrospective` 读数时，须标明事后估算。
- 已有波段记录时同时传入 `--swing-start` 和 `--swing-confirmed-at`，自动启用完整指标。两者均用北京时间 `YYYY-MM-DDTHH:MM`。起点包含该标签对应的整根分钟线，确认时点不能早于起点或晚于截止。最多 60 个交易日。缺少已确认起点时省略两项，不推断波段。API 对应可选字段为 `swing_start` 和 `swing_confirmed_at`。
- 连续量能从半场开盘分段。以前三窗成交量中位数为基准，相对量达到 1.30 倍或降至 0.70 倍时固定基准，同向连续三窗才标持续。高量回落仍用原基准，回到常量连续三窗后重建基准。缺失或成交不足中断计数。阈值用于描述，不构成交易信号。
- 历史分价按前 5 / 20 个交易日的全天连续竞价成交份数合并，给出成交峰值价和 70% 密集区。要求同一通达信节点、份额可比、同批未复权和前复权日线价格一致，且含竞价的常规时段总量与冻结日线相符。沪市 2026-07-06 之前的旧分笔时段暂不纳入。历史分钟补采限 32 页，分笔每天限 8 页、最多 21 天，分笔采集限 60 秒并受配置超时约束。首次可能较慢，完整历史日可复用。
- `quote_replay` 单列当天已存的腾讯快照，含实际报价时间、取得时间、五档、IOPV 和折溢价。未覆盖的时间点不可用，不插值。其他时点的回放独立于所选截止分钟。没有常驻采集。

主证据和退出码沿用[手动采集口径](../../strategies/volume-price/data/collection.md#手动采集一个时段)。单独核对 `metrics.status`、`metrics.cache_hit`、`metrics.evidence_file` 与 `metrics.evidence_sha256`。附件在当日目录下的 `metrics/<独立编号>/`，绑定主文件指纹、交易日历、上下文、来源和规则。启用扩展的日终采集按请求独立归档，保留原 `close/`。网页通过 `GET /api/v1/market/{symbol}/intraday?trade_date=YYYY-MM-DD` 读取已存完整模式报告和真实快照，通过 `POST /api/v1/market/{symbol}/intraday/collect` 按需采集，传入 `trade_date`、可选的 `cutoff` 与 `refresh`。

## 研究笔记与待执行计划

用户明确请求的研究、待核实问题、计划和复盘通过本地 `note` 命令或 API 留档。用 `context_version` 关联当时的资料，在 `body` 中记录框架版本、研究期间和资料截止时间。复盘时分别核对框架版本与资料中的行情规则版本。

`NoteInput.body` 最多 6000 字符。较长研究可将完整正文与来源证据保存在 Git 忽略的 `private/`。笔记正文保留框架版本、核心判断、证据分歧、情景、失效条件与文件引用。追加留档时保留旧笔记、报告和冻结证据。

当前研究写入前重新准备上下文，核对研究范围、行情和规则。依赖有变化时重评受影响的结论，外部证据另行核对时点。历史复盘写入前核对所使用的目标版本、附件和正文的证据范围，传入实际采用的版本。时段外可保留注明时点的研究笔记，三时段报告仍按对应窗口校验。研究和留档均使用手动入口。

Agent 可将下列合成复盘示例保存到 `private/`。按下方留档规则替换 `request_id`，把顶层 `context_version` 换成实际用于复盘的冻结版本，更新正文中的目标时点、证据模式和实际附件路径。

```json
{
  "request_id": "synthetic-historical-review",
  "category": "review",
  "author": "agent",
  "context_version": "0000000000000000000000000000000000000000000000000000000000000000",
  "body": "<实际交易日及截止时点>，<目标时点冻结或事后重建>。<结论及资料缺口>。主证据 <相对路径及 SHA-256>，规则快照 <相对路径及 SHA-256>，采集版本 <collection_version>，判断版本 <strategy_version>，模板版本 <template_version>。"
}
```

```bash
bash backend/entrypoints/research.sh note private/my-review.json
```

`category` 可选 `analysis`、`plan`、`review`；`based_on_report_id` 是可选的已有三时段报告ID。只有 `review` 可以填写 `resolves_note_id` 关闭已有计划。相同请求ID与相同内容安全重试，内容不同则拒绝，不静默覆盖。

### 量价策略本地留档

首次使用 CLI 冻结的证据出具报告时，沿用回执的 `request_id` 作为研究笔记标识，报告放在 `evidence_file` 所在目录。未通过 CLI 采集时，为本次研究生成 UUID。以下为默认目录，尖括号表示实际归档值。

```text
private/volume-price/<标的代码>/<YYYY-MM-DD>/<request_id>/   # 盘中、午间及带扩展采集的日终主证据
private/volume-price/<标的代码>/<YYYY-MM-DD>/metrics/<独立编号>/evidence.json  # 扩展附件
private/volume-price/<标的代码>/<YYYY-MM-DD>/close/          # 常规日终复盘（单日单份）
  report.html
  evidence.json
  supplemental-evidence.json   # 使用 --supplemental 或手工补查时生成
  rules/<摘要>.json            # 盘中、午间及扩展日终也在主证据旁保存规则快照
  evidence/<证据摘要>/         # 已发布日终报告绑定的证据副本
    evidence.json
    supplemental-evidence.json   # 仅在附件与主证据匹配时保存
```

CLI 冻结的 `evidence.json` 保存分析时段、证据截止与生成时间、依据版本、`market_evidence_file`、生效的采集参数与采集版本，以及实际取得的分钟线、可比样本和采集缺口。Agent 按[资料闸门](../../strategies/volume-price/data/evidence.md#资料闸门)复核，并将主动买卖、份额、两融等补充证据另存为附件，在报告或笔记中引用。保留冻结文件原文及指纹。补充资料注明来源、适用时间、取得时间和时区，行情另记复权口径、适用批次、量能单位及换算系数。

CLI 回执的 [`rule_snapshot`](../../strategies/volume-price/data/collection.md#采集与研究版本) 指向独立冻结的规则原文。将 `file` 转为项目相对路径，连同 `sha256`、`collection_version`、`strategy_version`、`template_version` 记入笔记正文。核对快照的 `request_id` 和 `evidence_sha256` 与原主证据对应。生成[日终报告](../../strategies/volume-price/templates/output.md#日终报告与证据副本)时将主请求标识填入 `evidenceRequestId`。笔记引用报告页脚指向的证据副本和文件指纹。规则快照与报告证据副本分别寻址，摘要不能互换。旧报告未保留副本且主文件已替换时，找不到匹配的原件须注明原行情无法复核。

相同笔记重试沿用原请求标识和内容。常规日终在 `close/` 原地更新，扩展日终以回执为准。复用已有证据撰写新结论时为新笔记生成新的 `request_id`，引用原主证据与实际采用的指标附件，不改写旧判断。

用 `note` 保存当前盘中分析或复盘，分别使用 `analysis` 或 `review`。笔记顶层 `context_version` 与报告和证据文件中的依据版本一致。正文记录分析时段、核心依据、资料缺口及相对于项目根的报告和证据路径。历史复盘还记录目标截止和证据模式。取得补充资料后，可引用原笔记并追加新记录。[手动证据与历史文件](../technical/research-context.md#手动证据与历史文件)

## 实际持仓更新

以下兼容入口用于本地账户维护。已有持仓、账本、证据与历史报告保留在本地。确认命令只在用户明确要求维护账户记录时使用。

真实账本以追加方式记录，写入时检查超卖和现金不足，新本金与投资变动分开核算。交易录入以实际成交为依据，基准份额保留原记录。已有账本记录可通过 `GET /api/v1/ledger` 查询。

把符合 `EntryInput` 契约的实际记录 JSON 放到 `private/`，再明确确认导入：

```bash
bash backend/entrypoints/research.sh record private/my-executed-record.json --confirm-executed
```

示例文件不预填虚构成交。记录须有唯一 `request_id`、带时区的 `occurred_at`，以及与类型匹配的金额或成交字段。首版基准按当日日末处理，仅接受基准日期之后且已经发生的记录；重复请求不能改变原内容。兼容API或脚本入账后都会刷新滚动上下文；刷新文件失败会保留已保存账本并给出警告，可重跑 `make context`。

若历史流水无法补齐，而用户明确要求以最新持仓为准，可以追加一次持仓确认，不改写初始基准，也不伪造成交：

```bash
bash backend/entrypoints/research.sh holdings private/confirmed-holdings.json --confirm-current
```

输入遵循 `HoldingsSnapshotInput`：保存持仓、可用资金、来源日期、`private/` 内原始证据路径与 SHA256，并提供由 `PortfolioService.account_version()` 获取的账户版本。份额和成本的推算须保留标记；截图价格的行情日期未知时继续标为未知。命令核对证据哈希，在写事务内核对账户版本，按唯一请求ID幂等追加。已存在的账本记录由快照水位覆盖，仍保留原文；确认之前的补录流水会被拒绝，须另行对账，避免重复入账。确认之后可对当前快照内证券记录真实买卖。

最新持仓仅供历史兼容账户接口使用，不进入 Agent 研究上下文、新时段报告或待接入的 Codex Agent 证据包。行情采集和趋势研究以独立观察列表为准。`broker_performance` 单独保留券商全部盈亏与收益率的截图口径，不据此反推本金或已实现盈亏。跨越未知历史期间的净入金、已实现盈亏和投资变动输出 `null`。`reported_total_assets_fen` 保留截图资产总额，`reported_assets_difference_fen` 保留与市值加可用资金的差额；差额不补记现金或收益，账户估算资产仍按实际分项合计。

## 数据来源与质量边界

- 日线：由 `research.data.daily.source` 选择通达信 `tdx`（当前来源）或东方财富 `eastmoney`，分别保存 raw 与 qfq，重取完整窗口以避免复权批次混用。通达信 MAC 返回原生前复权数据，成交量为股，来源记录包含节点和客户端版本。账户估值使用 raw；盘前与午间只使用上一已收盘交易日的日线。
- 应用午间快照：主备来源由 `research.data.intraday` 选择，接口和连接由 `research.data.sources` 配置，默认使用 AKShare `fund_etf_hist_min_em` 的未复权一分钟数据，失败或过期时尝试新浪报价；也可将新浪设为主来源，显式选择东方财富备用或禁用备用。具体字段及合法组合见[配置约定](../technical/configuration.md#行情数据源与接口)。一分钟数据的时间是 `minute_bar_end`；新浪报价时间是 `provider_quote_time`，不能称为真实成交发生时间或最终日线。两个来源都须有当天有效时间戳，旧报价不会通过午间校验。[AKShare 分时文档](https://akshare.akfamily.xyz/data/fund/fund_public.html)
- 分时研究。Agent 通过[量价采集 CLI](../../strategies/volume-price/data/collection.md#手动采集一个时段)取证，按[时段与请求](../../strategies/volume-price/README.md#三时段拆分)输出。应用午间快照仅覆盖其报价时点。
- 日历：首次缺少可用日历时，使用已核实的 [上交所2026年度休市公告](https://www.sse.com.cn/disclosure/announcement/general/c/c_20251222_10802507.shtml)，内置日历资源保存在 `backend/app/resources/exchange_calendar_2026.json`。它明确扣除公告休市区间，调休周末仍休市；不采用单纯工作日推断。已有且覆盖当前日期的导入日历会保留。年度文件只覆盖2026年，2027年和临时停市需要核实后更新，不自动延长覆盖。
- 程序检查日期、完整性、来源和价格关系，不能单靠接口请求成功证明上游价格绝对正确。行情失败保留原数据，报告携带采集错误，不静默提升旧缓存的可信度。

## 存储与界面

- 实际账户、行情、日历和追加式研究记录：`.data/trendfolio.sqlite3`。
- 程序生成的研究文件默认位于 `private/workflow/`，包括上下文、行情证据、报告和笔记副本及运行缓存。量价策略的手动证据放在 `private/volume-price/`。写入方、保留规则和版本字段见[工作流目录说明](../technical/research-context.md#存储与边界)。
- 时段规则报告与 Agent 笔记都保存在 `research_reports` 表，记录类型分别为 `session_analysis` 和 `agent_note`。量价和趋势研究的 HTML 报告通过笔记正文里的本地路径回查。
- 按需启动 `sh entrypoints/service.sh start`，打开[标的中心](http://127.0.0.1:8000/)管理 ETF 观察列表。选择标的后可查看本地趋势、手动预测，或切换到「行情资料」查看来源、交易日历与最近采集记录。手动更新行情时优先复用有效数据。历史报告与研究笔记通过本地 CLI／API 查看；旧定时运行资料只保留为历史文件和数据库记录，不再提供调度接口。

研究上下文、报告和笔记使用 `/api/v1/workflow/*` 接口。检查与本地准备不联网；网页补取按标的一次请求并受请求预算约束，失败后可继续检查剩余缺口。实际研究资料与数据库保存在 Git 忽略的本地路径。

采集、研究报告和 Agent 笔记均由手动命令或明确的页面操作触发，不再登记定时任务、补记漏跑或自动完成 Agent 结论。
