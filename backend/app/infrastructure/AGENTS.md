# 基础设施边界

- 本层不导入应用工厂、Router 或业务 Service。共享的数据库、日志和文件适配位于本目录，HTTP 请求、量价存储和本机 Agent 适配分别放在 `http/`、`volume_price/` 和 `agents/`。
- 包入口保持轻量，导入时不创建连接、配置日志或挂载应用。
- 资源由调用方显式创建与关闭；服务资源的生命周期由 `app/application.py` 管理。
- 业务异常类型保留在 `app/errors.py`，HTTP 映射不改变既有状态码和 request_id 契约。
- 标准库日志使用 `std_logging` 别名，与 Loguru 的 `logger` 区分。
