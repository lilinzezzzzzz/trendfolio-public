# Trendfolio

Trendfolio 是一款在本机运行的 ETF 研究工具。你可以在网页跟踪日线趋势和盘中量价，也可以让 Agent 复盘行情、预测走势并在到期后验证判断。研究按次发起，无须录入持仓。研究笔记关联当时的数据和规则，便于回查。

[项目介绍与产品愿景](output/html/Trendfolio%20项目介绍.html) · [文档索引](docs/README.md) · [研究策略](strategies/README.md)

## 安装与运行

准备 make、uv、Node.js、pnpm 和 jq。Python 和 Node.js 版本分别见 [`backend/.python-version`](backend/.python-version) 和 [`.nvmrc`](.nvmrc)，pnpm 版本见 [`frontend/package.json`](frontend/package.json) 的 `packageManager`。Python 链接的 [SQLite](docs/technical/database.md) 须为 3.51.3 或更高版本。

**已有数据库时，先用与库版本匹配的代码[停服并备份](docs/guides/database-maintenance.md#备份升级与恢复)。** `make setup` 会按锁文件安装依赖，并创建或升级默认数据库。日常启动不会自动迁移。

Makefile 默认通过 `mise exec -- pnpm` 运行前端命令。请安装 mise 并在项目根目录运行 `mise exec -- node -v`，确认版本与 `.nvmrc` 一致。使用 nvm 时，可先运行 `nvm install` 和 `nvm use`，再执行 `export PNPM=pnpm`，让当前终端的 make 直接使用 pnpm。

首次安装在项目根目录执行：

```sh
make setup
make build
sh entrypoints/service.sh start
```

启动成功后打开[标的中心](http://127.0.0.1:8000/)。默认地址还提供[健康检查](http://127.0.0.1:8000/api/health)和 [API 文档](http://127.0.0.1:8000/docs)。

### 服务管理

按需选择一条命令，串行执行。

```sh
sh entrypoints/service.sh status   # 查看实例信息，正常时显示 healthy
sh entrypoints/service.sh stop     # 停止当前实例
sh entrypoints/service.sh start    # 后台启动
sh entrypoints/service.sh restart  # 校验配置后重启
sh entrypoints/service.sh run      # 前台运行，Ctrl+C 停止
```

`start`、`run` 和 `restart` 默认使用 [`configs/app.toml`](configs/app.toml)。使用自定义配置时，启动和重启都要附上 `--config configs/app.local.toml`，文件须包含完整配置。依赖、日志和退出码见[服务运行说明](docs/technical/configuration.md#服务运行)。

## 日常研究

在标的中心点击「+」添加 ETF，进入标的详情后点击「更新行情」。在「行情资料」核对来源、交易日历和采集记录，再到「趋势与预测」查看结果。

| 想做什么               | 在哪里操作                                                                                                                                                                          |
| ---------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 查看日线趋势和数值预测 | 点「生成趋势预测」，用本地日线[外推未来 5、10、20 个交易日](docs/technical/trend-analysis.md#本地趋势预测)。                                                                        |
| 回看某一分钟           | 展开「[盘中量价与历史回看](docs/guides/agent-workflow.md#盘中量价与历史回看)」，选交易日和截止分钟，点「获取同窗指标」。                                                            |
| 管理 Markdown 策略     | 在[策略中心](http://127.0.0.1:8000/strategy)编辑、复制、导出或查看[历史修订](docs/technical/research-strategy.md#页面操作)。网页修订保存在数据库中，仓库策略在 `strategies/` 维护。 |

### 让 Agent 做研究

在有权读取仓库和运行终端命令的 Codex 项目会话里，直接给出 ETF 代码和问题。

- 「复盘 588170 今天上午的量价」会按[量价策略](strategies/volume-price/README.md)采集分钟行情，说明截至午间的量价变化。
- 「预测 588170 未来一周的走势」会按[趋势预测策略](strategies/trend-forecast/README.md)记录判断和失效条件。到期后可再问「验证上周对 588170 的预测」，验证结果单独留档。

在[本地设置](http://127.0.0.1:8000/settings)启用「本机 Codex」后，可在网页[新建或继续对话](docs/guides/agent-workflow.md#codex-对话)。网页对话使用受限文本模式。需要运行研究命令时，可在 Codex App 中打开同一会话。

**网页标的研究默认关闭**，需单独[启用 Agent 任务和标的研究](docs/technical/configuration.md#agent-任务)。启用后，在「趋势与预测」中[准备研究材料](docs/guides/agent-workflow.md#网页标的研究)，核对后提交给 Codex，结果通过校验后再确认留档。

### 从终端准备资料

在项目根目录按需执行，无须启动网页服务。

```sh
make research-sync  # 更新观察列表的日线和交易日历
make context        # 从本地资料准备研究上下文，返回冻结文件路径和版本
```

盘前、午间和收盘的程序规则报告分别使用 `make premarket`、`make midday` 和 `make close`。分钟级量价复盘另用 `volume-price` 采集。命令参数、时段和笔记留档见 [Agent 工作流](docs/guides/agent-workflow.md)。

## 开发与维护

- 用 `make help` 查看常用命令，用 `make doctor` 检查工具链和配置。前后端联调见 [Vite 开发](docs/technical/configuration.md#vite-开发)。
- [当前架构](docs/technical/architecture.md)说明模块职责和接口边界。[本地验证](docs/technical/architecture.md#本地验证)列出测试、构建、格式与 API 类型检查。
- [配置约定](docs/technical/configuration.md)说明行情源和私有路径。数据库默认在 `.data/`，研究文件和备份默认在 `private/`。升级与恢复见[数据库维护指南](docs/guides/database-maintenance.md)。

## 许可证

Trendfolio 的自有代码采用 [MIT 许可证](LICENSE)。第三方组件适用[各自的许可证](frontend/THIRD_PARTY_LICENSES.md)。
