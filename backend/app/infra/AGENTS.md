# 通用适配边界

- 提供数据库、日志、静态托管、中间件和 HTTP 异常映射；不导入应用工厂、Router 或业务 Service。
- 包入口保持轻量，导入时不创建连接、配置日志或挂载应用。
- 资源由调用方显式创建与关闭；服务资源的生命周期由 `app/application.py` 管理。
- 业务异常类型保留在 `app/errors.py`，HTTP 映射不改变既有状态码和 request_id 契约。
- 标准库日志使用 `std_logging` 别名，与 Loguru 的 `logger` 区分。
