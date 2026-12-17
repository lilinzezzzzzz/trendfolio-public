# 后端执行入口

- 本目录保留 `api.py`、维护 CLI、研究 Shell 和共享启动器；唯一服务 Shell 在项目根目录 `entrypoints/service.sh`，不保留 Python 服务控制器或兼容模块。
- `api.py` 只选择 `APP_CONFIG_FILE` 指定的完整 TOML（省略时选固定默认文件）并调用应用工厂；不初始化数据库、日志或运行资源。应用代码不反向导入入口包。
- `cli.py` 严格加载 --config，负责参数、导出和事件循环边界；服务导出只有配置来源、日志路径、启动与停止期限，不导出密钥。迁移开发通过 `db-check` / `db-revision`，使用独占临时库。
- 启停与进程管理遵循[服务管理契约](../../entrypoints/AGENTS.md#双项目服务管理契约)。不自动安装、构建、迁移或启动研究。
