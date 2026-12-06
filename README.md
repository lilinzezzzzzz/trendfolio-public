# Trendfolio

Trendfolio 是在本机使用的 ETF 研究工具。网页管理观察列表、查看行情和日线趋势。在具备仓库与终端权限的 Codex 项目会话中，用户可以让 Agent 复盘已发生的行情，或为未来走势留下可到期验证的判断。研究依据冻结在本地，可以从笔记回查当时使用的数据和规则。[研究策略入口](strategies/README.md) · [文档索引](docs/README.md) · [项目介绍与产品愿景](output/html/Trendfolio%20项目介绍.html)

## 安装与运行

准备 uv、nvm、make、jq 和 pnpm。Python 版本由 [`backend/.python-version`](backend/.python-version) 指定，Node.js 版本由 [`.nvmrc`](.nvmrc) 指定，pnpm 版本见 [`frontend/package.json`](frontend/package.json) 的 `packageManager`。SQLite 版本要求见[数据库契约](docs/technical/database.md)。

在项目根目录执行以下命令完成首次安装。已有数据库升级前，先按[数据库维护指南](docs/guides/database-maintenance.md#备份升级与恢复)停服并备份。

```bash
nvm install
nvm use
make setup
make build
sh entrypoints/service.sh start
```

`make setup` 按锁文件安装依赖，并迁移默认配置指向的数据库。启动后打开[标的中心](http://127.0.0.1:8000/)，即可在空库中添加 ETF 并开始研究。默认配置下也可访问 [API 文档](http://127.0.0.1:8000/docs)和[健康检查](http://127.0.0.1:8000/api/health)。

### 服务管理

```bash
sh entrypoints/service.sh start
sh entrypoints/service.sh status
sh entrypoints/service.sh stop
sh entrypoints/service.sh restart
sh entrypoints/service.sh run      # 前台运行，Ctrl+C 停止
```

`start`、`run` 和 `restart` 默认选择 [`configs/app.toml`](configs/app.toml)，也可传入 `--config configs/app.local.toml`。启停行为、退出码和日志位置见[服务运行说明](docs/technical/configuration.md#服务运行)。

## 日常研究

首次研究时，在[标的中心](http://127.0.0.1:8000/)添加 ETF 并更新行情。研究使用独立观察列表，无须录入持仓。

| 你要做的事                 | 入口与结果                                                                                                                                                                                       |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 复盘一只 ETF               | 在有终端权限的项目会话说“复盘〈ETF 代码〉”。Agent 选择盘中、午间或日终窗口，采集分钟线，返回八维判断和离线 HTML 报告。[量价策略](strategies/analysis/volume-price/README.md)                     |
| 预测未来走势或验证此前判断 | 在项目会话指定 ETF 和期限，或指明要验证的原预测。预测和验证分别留档。[趋势预测策略](strategies/analysis/trend-forecast/README.md)                                                                |
| 查看日线模型的数值预测     | 打开标的详情的「趋势与预测」，手动生成未来 5、10、20 个交易日的对数趋势外推。原始资料和采集状态在「行情资料」中查看。[模型口径](docs/technical/trend-analysis.md#本地趋势预测)                   |
| 编辑一份数据库策略         | 进入[策略中心](http://127.0.0.1:8000/strategy)编辑、复制或导出 Markdown，按修订查看历史。Agent 使用的两套仓库策略在 `strategies/` 维护。[页面操作](docs/technical/research-strategy.md#页面操作) |

在「本地设置」启用本机 Codex 后，可从网页新建、续聊项目会话，也可在桌面 App 打开同一会话。网页发送使用受限的文本对话模式。需要 Agent 读取仓库策略、执行采集或保存报告时，在具备相应权限的项目会话发起。[Codex 对话与权限](docs/guides/agent-workflow.md#codex-对话)

研究命令从项目根目录手动执行，独立于网页服务。

```bash
make research-sync  # 按需更新观察列表的日线和交易日历
make context        # 基于本地资料准备 Agent 上下文
```

需要程序生成的盘前、午间或收盘规则报告时，分别运行 `make premarket`、`make midday` 或 `make close`。量价复盘由 Agent 使用 `volume-price` 采集分钟证据，再按时段模板出具报告。[执行与留档](docs/guides/agent-workflow.md)

## 开发与维护

- [当前架构](docs/technical/architecture.md)说明模块职责、API 和数据边界。前端使用 [Semi Design](https://semi.design/zh-CN/start/getting-started) 开发。
- [配置约定](docs/technical/configuration.md)说明行情选源、自定义 TOML 和[前后端配置拆分与迁移](docs/technical/configuration.md#前后端配置拆分)。可选的 [Vite 开发模式](docs/technical/configuration.md#vite-开发)使用 `frontend/configs/vite.toml`。
- [工程检查](docs/technical/architecture.md#本地验证)列出测试、构建、格式和 API 类型校验命令。
- [数据库维护与迁移](docs/guides/database-maintenance.md)说明备份、升级、恢复和隔离迁移验证。

## 许可证

Trendfolio 的自有代码采用 MIT 许可证。第三方组件适用各自的许可证。[MIT 许可证](LICENSE) · [第三方许可声明](frontend/THIRD_PARTY_LICENSES.md)
